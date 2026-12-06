# SPDX-License-Identifier: Apache-2.0
"""`tf run` step 4: joining the model and SVA verdicts (issue LA7).

Most of this is pure: a join from records the two sides already produce, so the
comparison rules are pinned without a simulator. The end-to-end test needs the
pinned compiler *and* the simulator image, because it runs the same traces through
both; it skips with the reason where either is absent.

The join tests are deliberately about the cases that make a TF number misleading:
a law the plan never exercised (`null`, not `1.0`), a trace where an earlier
assertion stopped the simulation before the law's cycle (unobserved, not
agreement), and an assertion firing where the plan says the law is not about
(a finding about the plan, not a pass).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from bendeda import tf, tf_rtl, tf_run
from bendeda.conformance.vector_path import find_bend_toolchain, image_available, load_spec

ROOT = Path(__file__).resolve().parents[1]
B1 = ROOT / "tasks" / "seq" / "B1_fifo"
CORPUS = ROOT / "experiments" / "corpus" / "b1_fifo_rtl" / "submission"


def judge(fn: str, law: str, id: str, sva: str, *, ops: list[str], level: str = "any") -> tf.Judge:
    return tf.Judge(
        fn=fn,
        law=law,
        id=id,
        sva=sva,
        expression="true",
        signature="",
        params=(),
        op=ops[0] if len(ops) == 1 and ops[0] != "Reset" else None,
        plan={"level": level, "ops": ops, "observe": ["dout"], "window": 1},
    )


def cycle(number: int, op: str, count: int, verdicts: dict) -> dict:
    return {
        "cycle": number,
        "op": op,
        "din": 1 if op in ("Push", "PushPop") else None,
        "count": count,
        "head": 10,
        "second": 20,
        "verdicts": verdicts,
    }


def model(records, judges) -> tf.Report:
    rows = [tf.Row(item.id, item.sva) for item in judges]
    return tf.Report(
        task="T", traces=len(records), cycles=len(records[0]), seed=1,
        rows=rows, judges=list(judges), records=records,
    )


def bench(declared, verdicts) -> tf_rtl.BenchReport:
    return tf_rtl.BenchReport(image="img", image_id=None, declared=list(declared), verdicts=verdicts)


def clean(index: int, cycles: int) -> tf_rtl.TraceVerdict:
    return tf_rtl.TraceVerdict(trace=index, cycles=cycles, failure=None)


def fired(index: int, cycles: int, assertion: str, at: int) -> tf_rtl.TraceVerdict:
    return tf_rtl.TraceVerdict(
        trace=index,
        cycles=cycles,
        failure=tf_rtl.Failure(
            assertion=assertion, cycle=at, observed_at=at + 1, line=1, message="x"
        ),
    )


F07 = judge("tf_f07", "fifo_f07", "FIFO-F-07", "p_pop_full_next_head", ops=["Pop"], level="Full")
F11 = judge("tf_f11", "fifo_f11", "FIFO-F-11", "p_reset_empty", ops=["Reset"])


def trace() -> list[dict]:
    # Push to half, push to full, the pop the ordering law is about, then a reset.
    return [
        cycle(0, "Push", 0, {"tf_f07": True, "tf_f11": True}),
        cycle(1, "Push", 1, {"tf_f07": True, "tf_f11": True}),
        cycle(2, "Pop", 2, {"tf_f07": True, "tf_f11": True}),
        cycle(3, "Reset", 1, {"tf_f07": True, "tf_f11": True}),
    ]


class TestJoin(unittest.TestCase):
    def test_a_clean_trace_agrees_where_the_plan_exercises_the_law(self) -> None:
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty"], [clean(0, 4)]),
        )
        rows = {row.id: row for row in report.rows}
        # The pop law is about one cycle; the reset law about the reset cycle.
        self.assertEqual((rows["FIFO-F-07"].exercised, rows["FIFO-F-07"].agreed), (1, 1))
        self.assertEqual((rows["FIFO-F-11"].exercised, rows["FIFO-F-11"].agreed), (1, 1))
        self.assertEqual((rows["FIFO-F-07"].tf, rows["FIFO-F-11"].tf), (1.0, 1.0))
        self.assertEqual(report.exit_code(), tf_run.EXIT_OK)

    def test_an_assertion_that_fires_where_the_model_holds_is_a_disagreement(self) -> None:
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty"], [fired(0, 4, "p_pop_full_next_head", 2)]),
        )
        row = {item.id: item for item in report.rows}["FIFO-F-07"]
        self.assertEqual((row.exercised, row.agreed, row.disagreed), (1, 0, 1))
        self.assertEqual(row.first_disagreement["rtl"], "violated")
        self.assertEqual(row.first_disagreement["cycle"], 2)
        self.assertEqual(report.exit_code(), tf_run.EXIT_FINDING)

    def test_a_model_that_fails_a_law_the_rtl_kept_is_also_a_disagreement(self) -> None:
        cycles = trace()
        cycles[2]["verdicts"]["tf_f07"] = False
        report = tf_run.join(
            model([cycles], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty"], [clean(0, 4)]),
        )
        row = {item.id: item for item in report.rows}["FIFO-F-07"]
        self.assertEqual((row.agreed, row.disagreed), (0, 1))
        self.assertEqual(row.first_disagreement["rtl"], "held")

    def test_a_trace_stopped_before_the_law_cycle_is_unobserved_not_agreement(self) -> None:
        # `p_pop_full_count` fires at cycle 1, so the simulation never reaches the
        # cycle FIFO-F-07 is about. Counting that as agreement is how a stopped
        # trace becomes a perfect score.
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(
                ["p_pop_full_next_head", "p_reset_empty", "p_pop_full_count"],
                [fired(0, 4, "p_pop_full_count", 1)],
            ),
        )
        row = {item.id: item for item in report.rows}["FIFO-F-07"]
        self.assertEqual((row.exercised, row.tf), (0, None))
        self.assertIn("no comparable cycle", row.note)
        self.assertEqual(report.exit_code(), tf_run.EXIT_FINDING)

    def test_an_unexercised_law_is_null_and_fails_the_run(self) -> None:
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty"], [clean(0, 4)]),
        )
        report.rows[0].exercised = 0
        report.rows[0].agreed = 0
        report.rows[0].note = None
        self.assertIsNone(report.rows[0].tf)
        self.assertEqual(report.exit_code(), tf_run.EXIT_FINDING)

    def test_a_firing_outside_the_plan_is_a_finding_not_an_agreement(self) -> None:
        # The pop law cannot fire at cycle 0: the plan says it is about `Full` with
        # a pop, and the bench disagrees. That is a plan or translation defect.
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty"], [fired(0, 4, "p_pop_full_next_head", 0)]),
        )
        row = {item.id: item for item in report.rows}["FIFO-F-07"]
        # It is not a comparable instance (the model made no verdict there), so it
        # does not enter `exercised`; it is a finding of its own.
        self.assertEqual((row.exercised, row.unplanned), (0, 1))
        self.assertIn("where the plan does not exercise the law", row.note)
        self.assertEqual(report.exit_code(), tf_run.EXIT_FINDING)

    def test_an_assertion_no_law_translates_is_reported(self) -> None:
        report = tf_run.join(
            model([trace()], [F07, F11]),
            bench(["p_pop_full_next_head", "p_reset_empty", "p_untranslated"], [clean(0, 4)]),
        )
        self.assertEqual(report.untranslated, ["p_untranslated"])
        self.assertEqual(report.exit_code(), tf_run.EXIT_FINDING)

    def test_model_problems_make_the_run_nothing_measured(self) -> None:
        source = model([trace()], [F07, F11])
        source.problems.append("no fidelity_plan")
        report = tf_run.join(source, bench(["p_pop_full_next_head"], [clean(0, 4)]))
        self.assertEqual(report.exit_code(), tf_run.EXIT_NOTHING_MEASURED)


class TestStimulus(unittest.TestCase):
    SPEC = {
        "top": "b1_fifo",
        "clock": {"port": "clk", "period_ns": 10},
        "reset": {"port": "rst_n", "active_high": False, "cycles": 1},
        "inputs": [
            {"port": "push", "width": 1, "stimulus": "plan", "key": "push"},
            {"port": "pop", "width": 1, "stimulus": "plan", "key": "pop"},
            {"port": "din", "width": 32, "stimulus": "plan", "key": "din"},
        ],
        "outputs": [{"port": "dout", "width": 32}],
    }

    def test_the_reset_bit_is_the_only_thing_a_reset_op_changes(self) -> None:
        signals, resets = tf_run.signals_for(
            [[
                {"cycle": 0, "op": "Push", "din": 7},
                {"cycle": 1, "op": "Reset", "din": None},
            ]],
            self.SPEC,
        )
        self.assertEqual(signals[0], {"push": [1, 0], "pop": [0, 0], "din": [7, 0]})
        self.assertEqual(resets[0], [0, 1])

    def test_a_port_name_this_decoder_does_not_know_is_refused(self) -> None:
        spec = {**self.SPEC, "inputs": [{"port": "we", "width": 1, "stimulus": "plan", "key": "we"}]}
        with self.assertRaises(ValueError):
            tf_run.signals_for([[{"cycle": 0, "op": "Push", "din": 1}]], spec)


class TestEndToEnd(unittest.TestCase):
    """The whole path on the reference design: model, simulator, join."""

    def setUp(self) -> None:
        bun, cli = find_bend_toolchain()
        if not bun or not cli:
            self.skipTest("no pinned Bend compiler, so the model side was not measured")
        if not image_available():
            self.skipTest("the pinned simulator image is not present, so no assertion was observed")

    def test_the_reference_design_agrees_and_exercises_a_reset_law(self) -> None:
        report = tf_run.run(
            B1,
            dut=CORPUS / "dut.sv",
            spec=load_spec(CORPUS / "dut.json"),
            traces=7,
            cycles=6,
            # 3 + 3 + 1 covers both the batched loop and the single-trace tail.
            batch_size=3,
            build_timeout=900,
            run_timeout=300,
        )
        self.assertEqual(report.problems, [])
        self.assertEqual(len(report.rows), 19)
        self.assertEqual(report.untranslated, [])
        # The reference is clean, so every comparable cycle agrees; a row with no
        # comparable cycle is null rather than a perfect score.
        for row in report.rows:
            self.assertEqual(row.disagreed, 0, row.as_json())
            self.assertEqual(row.unplanned, 0, row.as_json())
            self.assertIn(row.tf, (None, 1.0), row.as_json())
        reset = next(row for row in report.rows if row.id == "FIFO-F-11")
        self.assertGreater(reset.exercised, 0, "the trace alphabet never asserted reset")


if __name__ == "__main__":
    unittest.main()
