"""Генетический поиск шифров (SPEC.md, разделы 15, 16, 18, 21).

Ход прогона:
  1. калибровка оценщика (обязательна; не прошла — прогон не запускается)
     и, по настройке, калибровка скорости;
  2. перезапуски с разными seed; в каждом — поколения DEAP (NSGA-II по
     умолчанию, или SPEA2, NSGA-III, одна цель с элитой), острова, иммигранты,
     адаптивная мутация, остановка по поколениям, бюджету атак, застою
     гиперобъёма или времени;
  3. лестница оценки: уровень 1 — каждый прогон (проверки + N атак на каждом
     языке), уровень 2 — лучшие доли поколения, уровень 3 — финалисты, эталоны
     и лучшие для каждого языка (все обучающие и резервные атаки, разные длины
     текста, повторы);
  4. файлы результатов в results/<дата_время>_<режим>/.

Сохранение прогресса — каждые N поколений (атомарно). «Продолжить прогон»
восстанавливает популяции, состояния генераторов, историю и кеш результатов.
Настройки прогона фиксируются в settings_used.json и посреди прогона
не меняются.
"""

from __future__ import annotations

import csv
import json
import math
import multiprocessing
import os
import pickle
import platform
import random
import sys
import time

import numpy as np
from deap import base, tools
from deap.tools import emo

from app import __version__
from app.attacks.calibration import calibrate, measure_speed, worker_count
from app.attacks.common import lang_data
from app.attacks.suite import reserve_attacks, training_attacks
from app.core.genome import Genome
from app.evolve import worker
from app.evolve.benchmarks import BENCHMARKS
from app.evolve.fitness import (CandidateStats, cost_for, combined_cost, hypervolume, level3_summary,
                                max_minutes, objectives, static_applicable, strength, violations,
                                weights)
from app.evolve.naming import cipher_name, plain_name
from app.evolve.operators import GenomeFactory

CHECKPOINT = "checkpoint.pkl"
STATE_VERSION = 1
BOUNDARY_KEYS = ("generation", "tasks", "islands", "rng", "py_random", "attacks", "runs", "stagnation",
                 "best_hv", "restart")


class StopRun(Exception):
    """Пользователь остановил прогон (прогресс сохраняется)."""


class Individual:
    """Особь DEAP: каноническая запись генома и приспособленность."""

    __slots__ = ("genome", "fitness")

    def __init__(self, genome: str, fitness_class):
        self.genome = genome
        self.fitness = fitness_class()


# ------------------------------------------------------------------ исполнитель задач

class Evaluator:
    """Задачи — в пуле процессов (spawn), либо (processes = 0) в этом же процессе."""

    def __init__(self, user_dir: str, values: dict, languages: list, processes: int, control):
        self.control = control
        self.pool = None
        if processes > 0:
            context = multiprocessing.get_context("spawn")
            self.pool = context.Pool(processes, initializer=worker.init_worker,
                                     initargs=(user_dir, values, languages))
        else:
            worker.init_worker(user_dir, values, languages)
        self.window = max(2, 2 * processes)

    def run(self, tasks: list[dict], on_result=None) -> list[dict]:
        """Результаты в порядке задач (порядок завершения на них не влияет)."""
        results: list = [None] * len(tasks)
        if self.pool is None:
            for i, task in enumerate(tasks):
                self.control()
                results[i] = worker.evaluate(task)
                if on_result:
                    on_result(results[i])
            return results
        pending, index, stop = {}, 0, None
        while index < len(tasks) or pending:
            while stop is None and index < len(tasks) and len(pending) < self.window:
                pending[index] = self.pool.apply_async(worker.evaluate, (tasks[index],))
                index += 1
            done = [i for i, job in pending.items() if job.ready()]
            for i in done:
                results[i] = pending.pop(i).get()
                if on_result:
                    on_result(results[i])
            if not done:
                time.sleep(0.02)
            if stop is None:
                try:
                    self.control()
                except StopRun as exc:
                    stop = exc                      # новые задачи не отдаём, ждём начатые
            if stop is not None and not pending:
                raise stop
        return results

    def close(self) -> None:
        if self.pool is not None:
            self.pool.terminate()
            self.pool.join()
            self.pool = None


# ------------------------------------------------------------------ сам поиск

class Engine:
    def __init__(self, settings, run_dir, user_dir: str, report=None, control=None,
                 processes: int | None = None, state: dict | None = None):
        self.settings = settings
        self.values = settings.as_flat()
        self.run_dir = run_dir
        self.user_dir = user_dir
        self.report = report or (lambda kind, payload=None: None)
        self.control = control or (lambda: None)
        self.processes = worker_count(settings) if processes is None else processes
        self.langs = list(settings["run.languages"])
        self.mode = settings["run.mode"]
        self.training = training_attacks(settings)
        self.reserve = reserve_attacks(settings)
        self.data = {lang: lang_data(lang, settings) for lang in self.langs}
        self.contexts = {lang: d.ctx for lang, d in self.data.items()}
        self.baselines = {lang: d.model.baseline for lang, d in self.data.items()}
        self.max_t = max_minutes(settings)
        self.fitness_class = type("CipherFitness", (base.Fitness,), {"weights": weights(settings)})
        self.mu = self.round4(settings["ga.population"])
        self.state = state or self.new_state()
        self.cache: dict[str, CandidateStats] = self.state["cache"]
        self.evaluator: Evaluator | None = None
        self.boundary: dict | None = None         # состояние на границе последнего поколения
        self.started = time.monotonic()
        # Эталоны оцениваются в обоих режимах (для сравнения); засеваются только в режиме A.
        self.benchmark_names = {genome.canonical(): title for title, genome in BENCHMARKS.values()}

    # --- состояние
    def new_state(self) -> dict:
        seed = self.settings["ga.seed"]
        if seed is None:
            seed = int(np.random.SeedSequence().entropy % (2**31 - 1))
        restarts = max(1, self.settings["ga.restarts"])
        seeds = [int(s.generate_state(1)[0] % (2**31 - 1))
                 for s in np.random.SeedSequence(seed).spawn(restarts)]
        return {"version": STATE_VERSION, "seed": seed, "seeds": seeds, "restart": 0, "generation": 0,
                "islands": None, "rng": None, "py_random": None, "history": [], "stagnation": 0,
                "best_hv": 0.0, "attacks": 0, "runs": 0, "elapsed": 0.0, "finished_pops": [],
                "cache": {}, "tasks": 0, "phase": "search", "finished": False}

    @staticmethod
    def round4(n: int) -> int:
        return max(4, int(math.ceil(n / 4.0)) * 4)

    def elapsed(self) -> float:
        return self.state["elapsed"] + time.monotonic() - self.started

    def log(self, text: str) -> None:
        line = time.strftime("%H:%M:%S ") + text
        try:
            with open(os.path.join(self.run_dir, "log.txt"), "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
        self.report("log", line)

    # --- кандидаты
    def stats(self, genome: str) -> CandidateStats:
        if genome not in self.cache:
            stats = CandidateStats(genome, born=self.state["generation"])
            g = Genome.parse(genome)
            v, problems, pipelines = violations(g, self.contexts, self.settings)
            stats.violation, stats.problems = v, problems
            if len(pipelines) == len(self.contexts):
                rng = np.random.default_rng(int(g.digest(), 16) % (2**32))
                for lang, pipeline in pipelines.items():
                    everything = static_applicable(pipeline, self.settings, rng)
                    stats.static[lang] = sorted(everything)
                    stats.applicable[lang] = sorted(everything & set(self.training))
                cost = combined_cost({lang: cost_for(p, self.settings, rng) for lang, p in pipelines.items()})
                cost["material"] = max(p.material_chars() for p in pipelines.values())
                cost["bits"] = min(p.keyspace_bits() for p in pipelines.values())
                stats.cost = cost
            self.cache[genome] = stats
        return self.cache[genome]

    def power(self, genome: str) -> dict:
        return strength(self.cache[genome], self.settings, self.langs, self.baselines, self.training)

    def worth_attacking(self, genome: str) -> bool:
        stats = self.stats(genome)
        return (stats.violation == 0 and stats.cost is not None) or genome in self.benchmark_names

    def refresh(self, individuals: list[Individual]) -> None:
        for ind in individuals:
            stats = self.stats(ind.genome)
            ind.fitness.values = objectives(stats, self.power(ind.genome), self.settings)

    def make(self, genome: str) -> Individual:
        return Individual(genome, self.fitness_class)

    # --- задачи
    def task_seed(self, *key: int) -> int:
        sequence = np.random.SeedSequence([self.state["seed"], self.state["tasks"], *key])
        self.state["tasks"] += 1
        return int(sequence.generate_state(1)[0])

    def plan_level1(self, genomes: list[str], rng: np.random.Generator) -> list[list[str]]:
        """Какие атаки в каждом прогоне: по весам, но каждый тип — не реже чем в доле прогонов."""
        per_run = self.settings["ladder.l1.attacks_per_run"]
        options = [sorted({c for lang in self.langs for c in self.cache[g].applicable.get(lang, ())})
                   for g in genomes]
        plans: list[list[str]] = [[] for _ in genomes]
        quota = int(math.ceil(self.settings["ladder.l1.min_attack_share"] * len(genomes)))
        for code in self.training:
            fits = [i for i, opts in enumerate(options) if code in opts and len(plans[i]) < per_run]
            if fits and quota:
                for i in rng.choice(fits, size=min(quota, len(fits)), replace=False):
                    plans[int(i)].append(code)
        for i, opts in enumerate(options):
            rest = [c for c in opts if c not in plans[i]]
            while len(plans[i]) < per_run and rest:
                w = np.asarray([max(self.settings[f"attacks.{c}.weight"], 0.0) for c in rest], dtype=float)
                w = w / w.sum() if w.sum() > 0 else np.full(len(rest), 1.0 / len(rest))
                code = rest[int(rng.choice(len(rest), p=w))]
                plans[i].append(code)
                rest.remove(code)
        return plans

    def level1(self, genomes: list[str], rng: np.random.Generator) -> None:
        unique = [g for g in dict.fromkeys(genomes) if self.worth_attacking(g)]
        plans = self.plan_level1(unique, rng)
        length = self.settings["ladder.l1.text_length"]
        tasks = [{"genome": g, "seed": self.task_seed(1), "checks": True,
                  "attacks": [{"lang": lang, "attack": code, "level": 1, "length": length}
                              for code in plan for lang in self.langs
                              if code in self.cache[g].applicable.get(lang, ())]}
                 for g, plan in zip(unique, plans)]
        self.execute(tasks, level=1)

    def level2(self, genomes: list[str], rng: np.random.Generator) -> None:
        extra = self.settings["ladder.l2.extra_attacks"]
        lengths = self.settings["ladder.l2.text_lengths"]
        tasks = []
        for g in dict.fromkeys(genomes):
            if not self.worth_attacking(g):
                continue
            stats = self.cache[g]
            jobs = []
            for lang in self.langs:
                options = list(stats.applicable.get(lang, ()))
                rng.shuffle(options)
                options.sort(key=lambda c: stats.tried(lang, c))   # ещё не пробовались — первыми
                for k, code in enumerate(options[:extra]):
                    jobs.append({"lang": lang, "attack": code, "level": 2,
                                 "length": lengths[(stats.l2_runs + k) % len(lengths)]})
            if jobs:
                tasks.append({"genome": g, "seed": self.task_seed(2), "attacks": jobs})
        self.execute(tasks, level=2)

    def execute(self, tasks: list[dict], level: int) -> None:
        if not tasks:
            return
        done = {"n": 0}

        def on_result(result: dict) -> None:
            done["n"] += 1
            self.state["attacks"] += result["attack_count"]
            self.progress(level, done["n"], len(tasks))

        for task, result in zip(tasks, self.evaluator.run(tasks, on_result)):
            self.absorb(result, level)
            if level == 1:
                self.state["runs"] += 1

    def absorb(self, result: dict, level: int) -> None:
        stats = self.cache[result["genome"]]
        for lang, info in result["langs"].items():
            if not info["reversible"] and stats.reversible:
                stats.reversible = False
                stats.violation += 100.0
                stats.problems.append("не расшифровывается (ошибка программы)")
                self.log(f"ОШИБКА: {result['genome']} не расшифровывается на {lang} — сообщите разработчику")
            if "checks" in info:
                stats.add_checks(lang, info["checks"])
        by_lang: dict[str, list] = {}
        for item in result["attacks"]:
            if level == 3:
                stats.add_level3(item["lang"], item["result"], item["length"])
            else:
                by_lang.setdefault(item["lang"], []).append(item["result"])
        for lang, results in by_lang.items():
            stats.add_attacks(lang, results, self.training)
        if level == 1:
            stats.runs += 1
        elif level == 2:
            stats.l2_runs += 1

    # --- поколения
    def initial_islands(self, factory: GenomeFactory) -> list[list[str]]:
        islands = max(1, self.settings["ga.islands"])
        size = self.round4(self.mu // islands) if islands > 1 else self.mu
        genomes = []
        if self.mode == "A" and self.settings["mode_a.seed_with_benchmarks"]:
            genomes += [g for g in self.benchmark_names if factory.valid(Genome.parse(g))]
        while len(genomes) < size * islands:
            genomes.append(factory.random_genome().canonical())
        return [genomes[i * size:(i + 1) * size] for i in range(islands)]

    def select_parents(self, pop: list[Individual], k: int) -> list[Individual]:
        how = self.settings["ga.parent_selection"]
        if how == "random":
            return tools.selRandom(pop, k)
        if how == "tournament" or self.settings["fitness.objectives"] == "one":
            return tools.selTournament(pop, k, self.settings["ga.tournament_size"])
        usable = len(pop) - len(pop) % 4               # selTournamentDCD берёт четвёрки
        if usable < 4:
            return tools.selRandom(pop, k)
        self.crowding(pop)
        chosen = []
        while len(chosen) < k:
            chosen += tools.selTournamentDCD(pop, usable)
        return chosen[:k]

    @staticmethod
    def crowding(pop: list[Individual]) -> None:
        for front in emo.sortNondominated(pop, len(pop)):
            emo.assignCrowdingDist(front)

    def survive(self, pool: list[Individual], k: int, pop: list[Individual]) -> list[Individual]:
        if self.settings["ga.dedupe_population"]:
            seen, unique, dupes = set(), [], []
            for ind in pool:
                (dupes if ind.genome in seen else unique).append(ind)
                seen.add(ind.genome)
            pool = unique + dupes[:max(0, k - len(unique))]
        if self.settings["fitness.objectives"] == "one":
            elite = tools.selBest(pop + pool, min(self.settings["ga.elite_count"], k))
            elite_ids = {id(e) for e in elite}
            rest = [ind for ind in pool if id(ind) not in elite_ids] or pool
            return [self.clone(e) for e in elite] + [self.clone(e) for e in tools.selTournament(
                rest, k - len(elite), self.settings["ga.tournament_size"])]
        how = self.settings["ga.selection"]
        if how == "spea2":
            chosen = tools.selSPEA2(pool, k)
        elif how == "nsga3":
            ref = tools.uniform_reference_points(len(weights(self.settings)), self.settings["ga.nsga3_divisions"])
            chosen = tools.selNSGA3(pool, k, ref)
        else:
            chosen = tools.selNSGA2(pool, k)
        return [self.clone(ind) for ind in chosen]

    def clone(self, ind: Individual) -> Individual:
        twin = self.make(ind.genome)
        twin.fitness.values = ind.fitness.values
        return twin

    def vary(self, parents: list[Individual], factory: GenomeFactory, mutation_prob: float) -> list[str]:
        s = self.settings
        weights_map = {name: s[f"ga.mutation_weights.{name}"] for name in
                       ("change_param", "replace_stage", "insert_stage", "delete_stage", "swap_stages",
                        "keyword_length")}
        two_point = s["ga.crossover_type"] == "two_point"
        children = []
        for i in range(0, len(parents) - 1, 2):
            a, b = Genome.parse(parents[i].genome), Genome.parse(parents[i + 1].genome)
            if factory.rng.random() < s["ga.crossover_prob"]:
                a, b = factory.crossover(a, b, two_point)
            children += [a, b]
        if len(parents) % 2:
            children.append(Genome.parse(parents[-1].genome))
        out = []
        for child in children:
            if factory.rng.random() < mutation_prob:
                count = int(factory.rng.integers(1, max(1, s["ga.mutations_per_individual"]) + 1))
                child = factory.mutate(child, weights_map, count)
            out.append(child.canonical())
        return out

    def mutation_prob(self) -> float:
        base_prob = self.settings["ga.mutation_prob"]
        after = max(1, self.settings["ga.adaptive_after"])
        stagnation = self.state["stagnation"]
        if not self.settings["ga.adaptive_mutation"] or stagnation < after:
            return base_prob
        top = max(base_prob, self.settings["ga.adaptive_mutation_max"])
        return min(top, base_prob + (top - base_prob) * (stagnation - after + 1) / after)

    def feasible_points(self, individuals: list[Individual]) -> list[tuple[float, float]]:
        points = []
        for ind in individuals:
            stats = self.cache[ind.genome]
            if stats.violation == 0 and stats.cost is not None:
                points.append((self.power(ind.genome)["S_eff"], stats.cost["minutes"]))
        return points

    def should_stop(self, generation: int) -> str:
        s = self.settings
        if s["run.budget_mode"] == "attacks":
            if self.state["attacks"] >= s["run.attack_budget"]:
                return "бюджет атак исчерпан"
        elif generation >= s["ga.generations"]:
            return "пройдены все поколения"
        if generation >= s["ga.generations"] * 10:
            return "предел поколений"
        if s["ga.stagnation_generations"] > 0 and self.state["stagnation"] >= s["ga.stagnation_generations"]:
            return f"застой: гиперобъём не растёт {self.state['stagnation']} поколений"
        if s["ga.max_hours"] > 0 and self.elapsed() >= s["ga.max_hours"] * 3600:
            return "истекло отведённое время"
        return ""

    def evolve(self) -> None:
        """Все перезапуски поиска (с места остановки, если прогон продолжается)."""
        s = self.settings
        while self.state["restart"] < len(self.state["seeds"]):
            r = self.state["restart"]
            seed = self.state["seeds"][r]
            rng = np.random.default_rng(seed)
            if self.state["rng"] is not None:
                rng.bit_generator.state = self.state["rng"]
                random.setstate(self.state["py_random"])
            else:
                random.seed(seed)
            factory = GenomeFactory(s, self.mode, self.contexts, rng)
            if self.state["islands"] is None:
                self.log(f"Перезапуск {r + 1} из {len(self.state['seeds'])}, seed {seed}: начальная популяция")
                self.state["generation"] = 0
                self.state["stagnation"], self.state["best_hv"] = 0, 0.0
                genomes = self.initial_islands(factory)
                self.level1([g for island in genomes for g in island], rng)
                islands = [[self.make(g) for g in island] for island in genomes]
                for island in islands:
                    self.refresh(island)
                self.state["islands"] = [[ind.genome for ind in island] for island in islands]
                self.after_generation(islands, rng)
            else:
                islands = [[self.make(g) for g in island] for island in self.state["islands"]]
                for island in islands:
                    self.refresh(island)
                self.log(f"Продолжение: перезапуск {r + 1}, поколение {self.state['generation']}")
            while True:
                reason = self.should_stop(self.state["generation"])
                if reason:
                    self.log(f"Остановка поиска: {reason}.")
                    break
                self.state["generation"] += 1
                offspring_sets = []
                lam = max(2, int(round(s["ga.offspring_ratio"] * len(islands[0]))))
                immigrants = int(round(s["ga.immigrants_fraction"] * len(islands[0])))
                for island in islands:
                    parents = self.select_parents(island, lam)
                    genomes = self.vary(parents, factory, self.mutation_prob())
                    genomes += [factory.random_genome().canonical() for _ in range(immigrants)]
                    offspring_sets.append(genomes)
                self.level1([g for genomes in offspring_sets for g in genomes], rng)
                new_islands = []
                for island, genomes in zip(islands, offspring_sets):
                    offspring = [self.make(g) for g in genomes]
                    self.refresh(island + offspring)
                    if s["ga.replacement"] == "mu_comma_lambda":
                        pool = offspring if len(offspring) >= len(island) else offspring + island
                    else:
                        pool = island + offspring
                    new_islands.append(self.survive(pool, len(island), island))
                islands = new_islands
                self.migrate(islands)
                self.after_generation(islands, rng)
            self.state["finished_pops"].append([ind.genome for island in islands for ind in island])
            self.state.update(restart=r + 1, islands=None, rng=None, py_random=None)
            self.boundary = None
            self.checkpoint()

    def migrate(self, islands: list[list[Individual]]) -> None:
        s = self.settings
        if len(islands) < 2 or self.state["generation"] % max(1, s["ga.migration_interval"]):
            return
        size = s["ga.migration_size"]
        movers = [tools.selBest(island, size) for island in islands]
        for i, island in enumerate(islands):
            incoming = movers[(i - 1) % len(islands)]
            worst = tools.selWorst(island, len(incoming))
            for out, new in zip(worst, incoming):
                island[island.index(out)] = self.clone(new)

    def after_generation(self, islands: list[list[Individual]], rng: np.random.Generator) -> None:
        s = self.settings
        everyone = [ind for island in islands for ind in island]
        top = int(math.ceil(len(everyone) * s["ladder.l2.top_fraction"]))
        ranked = sorted({ind.genome: ind for ind in everyone}.values(),
                        key=lambda ind: ind.fitness.wvalues, reverse=True)
        self.level2([ind.genome for ind in ranked[:max(1, top)]], rng)
        self.refresh(everyone)
        points = self.feasible_points(everyone)
        hv = hypervolume(points, self.max_t)
        if hv > self.state["best_hv"] + s["ga.stagnation_epsilon"]:
            self.state["best_hv"], self.state["stagnation"] = hv, 0
        else:
            self.state["stagnation"] += 1
        feasible = [p[0] for p in points]
        row = {"restart": self.state["restart"] + 1, "generation": self.state["generation"],
               "best_strength": max(feasible) if feasible else None,
               "mean_strength": float(np.mean(feasible)) if feasible else None,
               "hypervolume": hv, "feasible": len(feasible), "population": len(everyone),
               "attacks": self.state["attacks"], "runs": self.state["runs"],
               "seconds": round(self.elapsed(), 1)}
        self.state["history"].append(row)
        self.append_history(row)
        self.state["islands"] = [[ind.genome for ind in island] for island in islands]
        self.state["rng"] = rng.bit_generator.state
        self.state["py_random"] = random.getstate()
        self.boundary = {key: self.state[key] for key in BOUNDARY_KEYS}
        front = self.front_points(everyone)
        self.report("generation", {**row, "front": front, "best_history": [
            (h["generation"], h["best_strength"]) for h in self.state["history"]
            if h["restart"] == row["restart"]]})
        best = f"{row['best_strength']:.3f}" if feasible else "нет допустимых"
        self.log(f"Поколение {row['generation']}: лучшая стойкость {best}, допустимых {len(feasible)} "
                 f"из {len(everyone)}, гиперобъём {hv:.1f}, атак {self.state['attacks']}")
        if self.state["generation"] % max(1, s["perf.checkpoint_every"]) == 0:
            self.checkpoint()

    def front_points(self, individuals: list[Individual]) -> list[dict]:
        unique = list({ind.genome: ind for ind in individuals}.values())
        feasible = [ind for ind in unique if self.cache[ind.genome].violation == 0
                    and self.cache[ind.genome].cost is not None]
        if not feasible:
            return []
        first = emo.sortNondominated(feasible, len(feasible), first_front_only=True)[0]
        names = {ind.genome for ind in first}
        return [{"strength": self.power(ind.genome)["S_eff"], "minutes": self.cache[ind.genome].cost["minutes"],
                 "front": ind.genome in names, "name": plain_name(ind.genome)} for ind in feasible]

    # --- прогресс и сохранение
    def progress(self, level: int, done: int, total: int) -> None:
        s = self.settings
        planned = self.mu * (s["ga.generations"] + 1) * len(self.state["seeds"])
        fraction = min(1.0, self.state["runs"] / planned) if planned else 0.0
        elapsed = self.elapsed()
        eta = elapsed * (1 - fraction) / fraction if fraction > 0.01 else None
        self.report("progress", {"level": level, "done": done, "total": total,
                                 "generation": self.state["generation"], "generations": s["ga.generations"],
                                 "restart": self.state["restart"] + 1, "restarts": len(self.state["seeds"]),
                                 "runs": self.state["runs"], "attacks": self.state["attacks"],
                                 "speed": self.state["attacks"] / elapsed if elapsed > 0 else 0.0,
                                 "elapsed": elapsed, "eta": eta, "phase": self.state["phase"]})

    def checkpoint(self) -> None:
        self.state["elapsed"] = self.elapsed()
        self.started = time.monotonic()
        path = os.path.join(self.run_dir, CHECKPOINT)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            pickle.dump({"state": self.state, "values": self.values}, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        self.write_evaluations()

    def append_history(self, row: dict) -> None:
        path = os.path.join(self.run_dir, "history.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)

    # --- уровень 3 и итоги
    def ensure_evaluated(self, genome: str, rng: np.random.Generator) -> None:
        """Эталонам и лучшим для языков — хотя бы два прогона уровня 1 и один уровня 2."""
        stats = self.stats(genome)
        for _ in range(max(0, 2 - stats.runs)):
            self.level1([genome], rng)
        if stats.l2_runs == 0:
            self.level2([genome], rng)

    def choose_finalists(self) -> list[str]:
        pool = list(dict.fromkeys(g for pop in self.state["finished_pops"] for g in pop))
        feasible = [g for g in pool if self.cache[g].violation == 0 and self.cache[g].cost is not None
                    and g not in self.benchmark_names]
        if not feasible:
            return []
        individuals = [self.make(g) for g in feasible]
        self.refresh(individuals)
        front = emo.sortNondominated(individuals, len(individuals), first_front_only=True)[0]
        passed = [ind for ind in front if self.cache[ind.genome].l2_runs > 0] or front
        limit = self.settings["ladder.l3.max_finalists"]
        if len(passed) > limit:
            emo.assignCrowdingDist(passed)
            passed = sorted(passed, key=lambda ind: ind.fitness.crowding_dist, reverse=True)[:limit]
        return [ind.genome for ind in sorted(passed, key=lambda ind: ind.fitness.wvalues, reverse=True)]

    def language_bests(self, exclude: set) -> dict[str, list[str]]:
        count = self.settings["ladder.l3.per_language_finalists"]
        result = {}
        if count <= 0:
            return result
        candidates = [g for g, st in self.cache.items() if st.violation == 0 and st.cost is not None
                      and st.runs > 0 and g not in self.benchmark_names]
        for lang in self.langs:
            ranked = sorted(candidates, key=lambda g: (-self.power(g)["by_lang_eff"].get(lang, 0.0),
                                                       self.cache[g].cost["minutes"]))
            result[lang] = [g for g in ranked if g not in exclude][:count]
        return result

    def level3(self, groups: list[tuple[str, list[str]]]) -> None:
        """groups: (геном, языки). Все обучающие и резервные атаки, длины, повторы."""
        s = self.settings
        tasks = []
        for genome, langs in groups:
            stats = self.cache[genome]
            for lang in langs:
                usable = set(stats.static.get(lang, ()))
                plan = [(code, 1.0) for code in self.training if code in usable]
                plan += [(code, boost) for code, boost in self.reserve if code in usable]
                for length in s["ladder.l3.text_lengths"]:
                    jobs = [{"lang": lang, "attack": code, "level": 3, "length": length, "boost": boost}
                            for code, boost in plan for _ in range(s["ladder.l3.repeats"])]
                    tasks.append({"genome": genome, "seed": self.task_seed(3), "attacks": jobs})
        self.execute(tasks, level=3)

    def finish(self) -> dict:
        s = self.settings
        self.state["phase"] = "level3"
        self.boundary = None
        rng = np.random.default_rng(self.state["seed"] + 7)
        finalists = self.choose_finalists()
        if self.mode == "B" and s["mode_b.simplify_finalists"]:
            finalists = self.simplify(finalists, rng)
        bench = list(self.benchmark_names)
        bests = self.language_bests(set(finalists))
        self.log(f"Уровень 3: финалистов {len(finalists)}, эталонов {len(bench)}, "
                 f"лучших для языков {sum(len(v) for v in bests.values())}")
        for g in bench + [g for v in bests.values() for g in v]:
            self.ensure_evaluated(g, rng)
        groups = [(g, self.langs) for g in finalists + bench]
        extra: dict[str, list[str]] = {}
        for lang, genomes in bests.items():
            for g in genomes:
                extra.setdefault(g, []).append(lang)
        groups += list(extra.items())
        self.level3(groups)
        summary = self.write_results(finalists, bench, bests)
        self.state["finished"] = True
        self.state["phase"] = "done"
        self.checkpoint()
        return summary

    def simplify(self, finalists: list[str], rng: np.random.Generator) -> list[str]:
        """Режим B: убрать этапы, без которых стойкость падает не больше допуска."""
        tolerance = self.settings["mode_b.simplify_tolerance"]
        factory = GenomeFactory(self.settings, self.mode, self.contexts, rng)
        result = []
        for genome in finalists:
            current = genome
            changed = True
            while changed:
                changed = False
                g = Genome.parse(current)
                for i in range(len(g)):
                    shorter = Genome(g.stages[:i] + g.stages[i + 1:], g.mode)
                    if not shorter.stages or not factory.valid(shorter):
                        continue
                    candidate = shorter.canonical()
                    self.ensure_evaluated(candidate, rng)
                    if not self.worth_attacking(candidate):
                        continue
                    if self.power(candidate)["S_eff"] >= self.power(current)["S_eff"] - tolerance:
                        self.log(f"Упрощение: {current} → {candidate}")
                        current, changed = candidate, True
                        break
            if current not in result:
                result.append(current)
        return result

    def describe(self, genome: str, kind: str) -> dict:
        stats = self.cache[genome]
        power = self.power(genome)
        l3 = level3_summary(stats, self.settings["attacks.broken_threshold"])
        breaks = [v["min_break_length"] for v in l3.values() if v["min_break_length"]]
        failed = sorted({a for v in l3.values() for a in v["failed"]})
        passed = sorted({a for v in l3.values() for a in v["passed"]} - set(failed))
        cost = stats.cost or {}
        name = self.benchmark_names.get(genome) or cipher_name(genome, "ru")
        return {"name": name, "names": {lang: self.benchmark_names.get(genome) or cipher_name(genome, lang)
                                        for lang in ("ru", "en", "he")},
                "file_name": plain_name(genome) if genome not in self.benchmark_names else
                "benchmark_" + Genome.parse(genome).digest()[:6],
                "kind": kind, "genome": genome, "mode": Genome.parse(genome).mode,
                "stages": len(Genome.parse(genome)), "strength": power["S_eff"], "strength_raw": power["S"],
                "strength_by_lang": power["by_lang"], "strength_by_lang_eff": power["by_lang_eff"],
                "coverage": power["coverage"], "weakest_attack": power["weakest"],
                "minutes": cost.get("minutes"), "minutes_base": cost.get("minutes0"),
                "cost_prep": cost.get("prep"), "cost_per_letter": cost.get("per_letter"),
                "error_spread": cost.get("error"), "key_chars": cost.get("material"),
                "key_bits": cost.get("bits"), "violation": stats.violation, "problems": stats.problems,
                "runs": stats.runs, "l2_runs": stats.l2_runs, "attacks_total": stats.attacks,
                "accuracy": {k: float(np.mean(v)) for k, v in stats.accuracies.items()},
                "checks": {lang: {c: float(np.mean(v)) for c, v in checks.items()}
                           for lang, checks in stats.checks.items()},
                "level3": l3, "min_break_length": min(breaks) if breaks else None,
                "max_tested_length": max(self.settings["ladder.l3.text_lengths"]),
                "attacks_failed": failed, "attacks_passed": passed}

    def write_results(self, finalists, bench, bests) -> dict:
        entries = [self.describe(g, "finalist") for g in finalists]
        entries += [self.describe(g, "benchmark") for g in bench]
        for lang, genomes in bests.items():
            for g in genomes:
                entry = self.describe(g, "language_best")
                entry["best_for"] = lang
                entries.append(entry)
        result = {"run_id": os.path.basename(self.run_dir), "mode": self.mode, "languages": self.langs,
                  "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "seed": self.state["seed"],
                  "generations": self.state["generation"], "attacks": self.state["attacks"],
                  "seconds": round(self.elapsed(), 1), "baselines": self.baselines,
                  "threshold": self.settings["attacks.broken_threshold"],
                  "version": __version__, "candidates": entries}
        path = os.path.join(self.run_dir, "pareto.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=float)
        os.replace(tmp, path)
        self.write_evaluations()
        return result

    def write_evaluations(self) -> None:
        path = os.path.join(self.run_dir, "evaluations.csv")
        fields = ["genome", "name", "runs", "l2_runs", "attacks", "strength", "strength_raw"] + \
            [f"strength_{lang}" for lang in self.langs] + \
            ["minutes", "minutes_base", "error_spread", "key_chars", "key_bits", "violation", "problems"]
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(fields)
            for genome, stats in self.cache.items():
                power = self.power(genome)
                cost = stats.cost or {}
                writer.writerow([genome, plain_name(genome), stats.runs, stats.l2_runs, stats.attacks,
                                 round(power["S_eff"], 4), round(power["S"], 4)]
                                + [round(power["by_lang"].get(lang, 0.0), 4) for lang in self.langs]
                                + [cost.get("minutes"), cost.get("minutes0"), cost.get("error"),
                                   cost.get("material"), cost.get("bits"), round(stats.violation, 4),
                                   "; ".join(stats.problems)])
        os.replace(tmp, path)

    # --- весь прогон
    def run(self) -> dict:
        self.evaluator = Evaluator(self.user_dir, self.values, self.langs, self.processes, self.control)
        try:
            if self.state["phase"] == "search":
                self.evolve()
            return self.finish()
        except StopRun:
            if self.boundary is not None and self.state["phase"] == "search":
                self.state.update(self.boundary)     # продолжим с границы законченного поколения
            self.log("Прогон остановлен пользователем; прогресс сохранён — его можно продолжить.")
            self.checkpoint()
            raise
        finally:
            self.evaluator.close()


# ------------------------------------------------------------------ папка прогона

def versions() -> dict:
    import deap
    import numba
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR
    except ImportError:
        PYQT_VERSION_STR = ""
    return {"program": __version__, "python": platform.python_version(), "numpy": np.__version__,
            "numba": numba.__version__, "deap": getattr(deap, "__version__", ""), "pyqt6": PYQT_VERSION_STR,
            "platform": f"{platform.system()} {platform.machine()}"}


def new_run_dir(results_dir, mode: str) -> str:
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path = os.path.join(str(results_dir), f"{stamp}_{mode}")
    suffix = 1
    while os.path.exists(path):
        suffix += 1
        path = os.path.join(str(results_dir), f"{stamp}_{mode}_{suffix}")
    os.makedirs(path)
    os.makedirs(os.path.join(path, "reports"), exist_ok=True)
    return path


def write_settings_used(run_dir: str, settings, seed: int, seeds: list) -> None:
    data = {"settings": settings.as_nested(), "seed": seed, "restart_seeds": seeds,
            "languages": settings["run.languages"], "mode": settings["run.mode"], "versions": versions(),
            "started": time.strftime("%Y-%m-%d %H:%M:%S"), "command": sys.argv[:1]}
    with open(os.path.join(run_dir, "settings_used.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_checkpoint(run_dir: str) -> dict:
    with open(os.path.join(run_dir, CHECKPOINT), "rb") as f:
        return pickle.load(f)


def prepare_run(settings, run_dir: str, report, rng: np.random.Generator) -> bool:
    """Калибровка оценщика (обязательно) и скорости (по настройке). False — прогон не запускать."""
    langs = list(settings["run.languages"])
    report("status", "Калибровка оценщика: атаки на заведомо слабых шифрах…")
    calibration = calibrate(settings, langs, rng, lambda d, t, text: report("calibration_progress",
                                                                             {"done": d, "total": t,
                                                                              "text": text}))
    with open(os.path.join(run_dir, "calibration.json"), "w", encoding="utf-8") as f:
        json.dump(calibration, f, ensure_ascii=False, indent=2)
    report("calibration", calibration)
    if not calibration["passed"]:
        return False
    if settings["perf.auto_speed_calibration"]:
        report("status", "Калибровка скорости…")
        speed = measure_speed(settings, langs, rng, repeats=2)
        report("speed", speed)
    return True
