"""Модульные тесты для Spektr_Komplekt (паритет логики MeasureJ2 Opr.Spektr)."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import MagicMock

from Spektr_Komplekt.constants import BR_POSITIONS
from Spektr_Komplekt.excel_export import export_komplekt_to_excel
from Spektr_Komplekt.komplekt import SpektrKomplekt
from Spektr_Komplekt.models import PsiNumbers, SpektrBorders
from Spektr_Komplekt.repository import SpektrRepository


class TestSpektrKomplektLogic(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = SpektrRepository(rq_service=MagicMock())
        self.borders = SpektrBorders()

    def test_psi_numbers_roundtrip(self) -> None:
        nums = PsiNumbers("101\t102\t103\t")
        self.assertEqual(nums.count, 3)
        self.assertTrue(nums.contains("102"))
        nums.delete_number("102")
        self.assertEqual(nums.numbers, ["101", "103"])
        nums.add_number("104")
        self.assertEqual(nums.get_str(), "101\t103\t104\t")

    def test_br_positions_layout(self) -> None:
        self.assertEqual(len(BR_POSITIONS["1"]), 10)
        self.assertEqual(len(BR_POSITIONS["2"]), 11)
        self.assertEqual(len(BR_POSITIONS["3"]), 11)
        self.assertEqual(len(BR_POSITIONS["4"]), 11)
        self.assertEqual(BR_POSITIONS["1"][0], "-12")
        self.assertEqual(BR_POSITIONS["1"][-1], "-21")
        self.assertEqual(BR_POSITIONS["4"][-1], "21")

    def test_classify_group_f_and_tch(self) -> None:
        self.assertEqual(self.repo.classify_group_f(-200, self.borders), "I")
        self.assertEqual(self.repo.classify_group_f(-150, self.borders), "II")
        self.assertEqual(self.repo.classify_group_f(100, self.borders), "III")
        self.assertEqual(self.repo.classify_group_f(250, self.borders), "IV")
        self.assertEqual(self.repo.classify_group_f(999, self.borders), "Брак")
        self.assertEqual(self.repo.classify_group_f(1e30, self.borders), "Брак")

        self.assertEqual(self.repo.classify_group_tch(15, -10, self.borders), "А")
        self.assertEqual(self.repo.classify_group_tch(40, -40, self.borders), "Б")
        self.assertEqual(self.repo.classify_group_tch(80, -80, self.borders), "Брак")

    def test_priority_pair_matching(self) -> None:
        pool = [
            {"N": "001", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -200, "R": 45, "Fmax": 10, "Fmin": -10},
            {"N": "002", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -50, "R": 85, "Fmax": 12, "Fmin": -8},
            {"N": "003", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -10, "R": 140, "Fmax": 5, "Fmin": -5},
        ]
        pair = self.repo.match_pair_from_pool(pool, self.borders)
        self.assertEqual(len(pair), 2)
        self.assertEqual(pair[0]["N"], "001")
        self.assertEqual(pair[1]["N"], "002")

    def test_komplekt_cn_and_excel_export(self) -> None:
        mock_repo = MagicMock(spec=SpektrRepository)
        mock_repo.rq = MagicMock()
        mock_repo.load_cn_data.return_value = [{"F": -100, "Cn": "12"}, {"F": 100, "Cn": "18"}]
        mock_repo.get_freq_list.return_value = [{"Position": "-12", "Freq": "45000"}]

        kmpl = SpektrKomplekt(filter_type=1, repo=mock_repo)
        ok = kmpl.add_block_data(
            [
                {"N": "1001", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": -90, "R": 50, "Note": "Тест"},
                {"N": "1002", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": 80, "R": 60, "Note": "Тест"},
            ],
            "45000",
        )
        self.assertTrue(ok)
        self.assertEqual(kmpl.blocks["-12"]["Blok1"]["Cn"], "12")
        self.assertEqual(kmpl.blocks["-12"]["Blok2"]["Cn"], "18")

        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "test_komplekt.xlsx")
            result_path = export_komplekt_to_excel(kmpl, xlsx_path)
            self.assertTrue(os.path.exists(result_path))
            self.assertGreater(os.path.getsize(result_path), 1000)


if __name__ == "__main__":
    unittest.main()
