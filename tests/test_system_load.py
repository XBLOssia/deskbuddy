import unittest

from deskbuddy.system_load import CORE_BUSY, CPU_BUSY, GPU_BUSY, HISTORY_POINTS, LoadDetector, LoadHistory, gpu_utilization


class SystemLoadTest(unittest.TestCase):
    def test_graph_history_keeps_two_minutes_and_leaves_missed_buckets_empty(self):
        history = LoadHistory()
        history.record(11, 2, 0.1)
        history.record(40, None, 116.1)
        history.record(34, 71, 120.1)
        series = history.snapshot(120.5)
        self.assertEqual(len(series), HISTORY_POINTS)
        self.assertEqual(series[0], (11, 2))
        self.assertEqual(series[-3:], ((40, None), (None, None), (34, 71)))
        self.assertEqual(history.snapshot(122.1)[0], (None, None))
        self.assertEqual(history.snapshot(244.1), ((None, None),) * HISTORY_POINTS)

    def test_high_load_needs_ten_seconds_and_clears_below_the_lower_threshold(self):
        detector = LoadDetector()
        for now in range(0, 10, 2):
            self.assertEqual(detector.update(90, {}, 91, now), 0)
        self.assertEqual(detector.update(90, {}, 91, 10), CPU_BUSY | GPU_BUSY)
        self.assertEqual(detector.update(85, {}, 85, 12), CPU_BUSY | GPU_BUSY)
        for now in (14, 16, 18):
            self.assertEqual(detector.update(80, {}, 80, now), CPU_BUSY | GPU_BUSY)
        self.assertEqual(detector.update(80, {}, 80, 20), 0)

    def test_single_core_must_be_the_same_core_across_samples(self):
        detector = LoadDetector()
        for index, now in enumerate(range(0, 20, 2)):
            cores = {"0,0": 96 if index % 2 else 21, "0,1": 21 if index % 2 else 98}
            self.assertEqual(detector.update(60, cores, None, now), 0)
        for now in range(20, 28, 2):
            self.assertEqual(detector.update(58, {"0,0": 97, "0,1": 20}, None, now), 0)
        self.assertEqual(detector.update(58, {"0,0": 97, "0,1": 20}, None, 28), CORE_BUSY)
        self.assertEqual(detector.update(58, {"0,0": 97}, None, 60), 0)

    def test_gpu_aggregates_processes_on_the_same_engine_and_caps_at_100(self):
        engine = "luid_0x00000000_0x0000abcd_phys_0_eng_0_engtype_3D"
        samples = {f"pid_1_{engine}": 53, f"pid_2_{engine}#1": 42,
                   f"pid_3_{engine.replace('eng_0', 'eng_1')}": 70,
                   f"pid_4_{engine.replace('abcd', '0123')}": 61}
        self.assertEqual(gpu_utilization(samples), 95)
        samples[f"pid_5_{engine}"] = 9
        self.assertEqual(gpu_utilization(samples), 100)
        self.assertIsNone(gpu_utilization({"_Total": 34}))
