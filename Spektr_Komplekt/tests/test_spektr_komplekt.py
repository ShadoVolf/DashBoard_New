"""Модульные тесты для Spektr_Komplekt (паритет логики MeasureJ2 + пакетный подбор + блокировка)."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from Spektr_Komplekt.constants import BR_POSITIONS
from Spektr_Komplekt.excel_export import export_komplekt_to_excel, export_komplekt_to_pdf
from Spektr_Komplekt.komplekt import SpektrKomplekt, resonator_key
from Spektr_Komplekt.models import PsiNumbers, SpektrBorders
from Spektr_Komplekt.repository import SpektrRepository
from Spektr_Komplekt.rq_service import SpektrRQService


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

    def test_priority_pair_matching_and_reservation_lock(self) -> None:
        pool = [
            {"N": "001", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -200, "R": 45, "Fmax": 10, "Fmin": -10},
            {"N": "002", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -50, "R": 85, "Fmax": 12, "Fmin": -8},
            {"N": "003", "MSK": "M1", "Measure_ID": 10, "Filtr_Freq": -10, "R": 60, "Fmax": 5, "Fmin": -5},
        ]
        reserved: set[tuple[str, str]] = set()
        pair = self.repo.match_pair_from_pool(pool, self.borders, reserved_keys=reserved)
        self.assertEqual(len(pair), 2)
        self.assertEqual(pair[0]["N"], "001")
        self.assertEqual(pair[1]["N"], "002")

        # Блокируем собранные резонаторы - повторный подбор не должен их выбирать
        reserved.add(resonator_key(pair[0]))  # type: ignore[arg-type]
        reserved.add(resonator_key(pair[1]))  # type: ignore[arg-type]
        second_pair = self.repo.match_pair_from_pool(pool, self.borders, reserved_keys=reserved)
        self.assertEqual(second_pair, [])

    def test_komplekt_cn_summary_and_exports(self) -> None:
        mock_repo = MagicMock(spec=SpektrRepository)
        mock_repo.rq = MagicMock()
        mock_repo.load_cn_data.return_value = [{"F": -100, "Cn": "12"}, {"F": 100, "Cn": "18"}]
        mock_repo.get_freq_list.return_value = [{"Position": "-12", "Freq": "45000"}]

        kmpl = SpektrKomplekt(filter_type=1, repo=mock_repo)
        reserved: set[tuple[str, str]] = set()
        ok = kmpl.add_block_data(
            [
                {"N": "1001", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": -90, "R": 50, "GroupF": "II", "GroupTCH": "А", "Note": "Тест"},
                {"N": "1002", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": 80, "R": 60, "GroupF": "III", "GroupTCH": "А", "Note": "Тест"},
            ],
            "45000",
            reserved_keys=reserved,
        )
        self.assertTrue(ok)
        self.assertEqual(kmpl.blocks["-12"]["Blok1"]["Cn"], "12")
        self.assertEqual(kmpl.blocks["-12"]["Blok2"]["Cn"], "18")
        self.assertEqual(len(reserved), 2)

        stats = kmpl.get_summary_stats()
        self.assertEqual(stats["ok"], 1)
        self.assertEqual(stats["resonators"], 2)

        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = os.path.join(tmpdir, "test_komplekt.xlsx")
            result_xlsx = export_komplekt_to_excel(kmpl, xlsx_path)
            self.assertTrue(os.path.exists(result_xlsx))
            self.assertGreater(os.path.getsize(result_xlsx), 1000)

            try:
                import reportlab  # noqa: F401
                pdf_path = os.path.join(tmpdir, "test_komplekt.pdf")
                result_pdf = export_komplekt_to_pdf(kmpl, pdf_path, open_after=False)
                self.assertTrue(os.path.exists(result_pdf))
                self.assertGreater(os.path.getsize(result_pdf), 1000)
            except ImportError:
                pass

    def test_get_freq_available_counts_aggregates_nominals(self) -> None:
        with patch(
            "Spektr_Komplekt.repository.fetch_all",
            return_value=[
                {"f": 45000.0, "cnt": 7},
                {"f": 45500.25, "cnt": 3},
                {"f": 46000.5, "cnt": None},
            ],
        ):
            counts = self.repo.get_freq_available_counts()
        self.assertEqual(counts[45000.0], 7)
        self.assertEqual(counts[45500.25], 3)
        self.assertEqual(counts[46000.5], 0)

    def test_load_msk_list_uses_ref_table_for_filtered_query(self) -> None:
        self.repo._msk_ref_populated = True
        state = {"base_sql": "", "ref_queries": 0}
        base_rows = [
            {"MSK": "M1", "MSK_ID": "1", "Nominal": 45000.0, "Count": 5, "Numbers": "", "Measure_ID": "10"},
            {"MSK": "M2", "MSK_ID": "2", "Nominal": 45000.0, "Count": 3, "Numbers": "", "Measure_ID": "11"},
        ]

        def fake_fetch_all(_kind, stmt, params=None, conn=None):
            sql = str(stmt)
            if "Spektr_Blocks" in sql:
                return [{"Freq": 45000.0, "Position": "1"}]
            if "Spektr_MSK_Ref" in sql:
                state["ref_queries"] += 1
                return [{"MSK": "M2"}, {"MSK": "M1"}]
            state["base_sql"] = sql
            return base_rows

        with patch("Spektr_Komplekt.repository.fetch_all", side_effect=fake_fetch_all), patch.object(
            SpektrRepository, "_get_blocks_pos", return_value={}
        ):
            res = self.repo.load_msk_list(filter_type="1", freq=None, show_blank=False)

        self.assertEqual(state["ref_queries"], 1)
        self.assertNotIn("ROUND", state["base_sql"].upper())
        self.assertIn('"MSK" IN', state["base_sql"].upper())
        self.assertEqual(res["counts"]["MSK"], 2)
        self.assertEqual([item["msk"] for item in res["items"]], ["M1", "M2"])
        self.assertIsInstance(res["elapsed_ms"], int)

    def test_load_msk_list_falls_back_without_ref(self) -> None:
        state = {"base_sql": ""}

        def fake_fetch_all(_kind, stmt, params=None, conn=None):
            sql = str(stmt)
            if "Spektr_Blocks" in sql:
                return [{"Freq": 45000.0, "Position": "1"}]
            state["base_sql"] = sql
            return [
                {"MSK": "M1", "MSK_ID": "1", "Nominal": 45000.0, "Count": 5, "Numbers": "", "Measure_ID": "10"}
            ]

        with patch("Spektr_Komplekt.repository.fetch_all", side_effect=fake_fetch_all), patch.object(
            SpektrRepository, "_get_blocks_pos", return_value={}
        ):
            res = self.repo.load_msk_list(filter_type="1", freq=None, show_blank=False)

        self.assertIn("ROUND", state["base_sql"].upper())
        self.assertEqual(res["counts"]["MSK"], 1)

    def test_refresh_msk_ref_rebuilds_via_server_side_sql(self) -> None:
        executed: list[str] = []
        with patch(
            "Spektr_Komplekt.repository.execute_stmt",
            side_effect=lambda _kind, stmt, params=None, conn=None: executed.append(str(stmt)) or 0,
        ), patch("Spektr_Komplekt.repository.mysql_tx") as mock_tx:
            mock_conn = mock_tx.return_value.__enter__.return_value
            mock_conn.execute.side_effect = lambda stmt, *a, **k: executed.append(str(stmt))
            self.repo.refresh_msk_ref()

        self.assertTrue(self.repo._msk_ref_populated)
        joined = "\n".join(executed)
        self.assertIn("CREATE TABLE IF NOT EXISTS Spektr_MSK_Ref", joined)
        self.assertIn("DELETE FROM Spektr_MSK_Ref", joined)
        self.assertIn("INSERT INTO Spektr_MSK_Ref", joined)
        self.assertIn("ROUND(Nominal", joined)

    def test_schedule_msk_ref_refresh_single_flight(self) -> None:
        self.repo._msk_ref_lock.acquire()
        try:
            with patch("Spektr_Komplekt.repository.threading.Thread") as mock_thread:
                self.repo.schedule_msk_ref_refresh()
                mock_thread.assert_not_called()
        finally:
            self.repo._msk_ref_lock.release()
        with patch("Spektr_Komplekt.repository.threading.Thread") as mock_thread:
            self.repo.schedule_msk_ref_refresh()
            mock_thread.assert_called_once()

    def test_archive_query_avoids_date_format_bind_bug(self) -> None:
        rq = SpektrRQService()
        rq._tracking_tables_ready = True
        with patch(
            "Spektr_Komplekt.rq_service.fetch_all",
            return_value=[{"MSK": "M-10", "CloseDate": datetime(2026, 12, 1, 10, 15, 0), "Operator": "ivanov"}],
        ) as mock_fetch:
            rows = rq.get_close_msk_by_date("2026-11-01", "2026-12-02")
            sql_text = mock_fetch.call_args[0][1]
            self.assertNotIn("%i", sql_text)
            self.assertNotIn("%s", sql_text)
            self.assertIsNone(rq.last_error)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["Close"], "2026-12-01 10:15:00")

    def test_komplekt_save_uses_bulk_msk_update(self) -> None:
        mock_repo = MagicMock(spec=SpektrRepository)
        mock_repo.rq = MagicMock()
        mock_repo.create_spektr_id.return_value = "77"
        mock_repo.load_cn_data.return_value = [{"F": 0, "Cn": "15"}]
        mock_repo.get_freq_list.return_value = [
            {"Position": "-12", "Freq": "45000"},
            {"Position": "-13", "Freq": "46000"},
        ]
        mock_repo.get_msk_numbers_batch.return_value = {
            "M1": PsiNumbers("101\t102\t"),
            "M2": PsiNumbers("201\t202\t"),
        }

        kmpl = SpektrKomplekt(filter_type=1, repo=mock_repo)
        kmpl.add_block_data(
            [{"N": "101", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": 0},
             {"N": "102", "MSK": "M1", "Measure_ID": 1, "Filtr_Freq": 10}],
            "45000",
        )
        kmpl.add_block_data(
            [{"N": "201", "MSK": "M2", "Measure_ID": 2, "Filtr_Freq": 0},
             {"N": "202", "MSK": "M2", "Measure_ID": 2, "Filtr_Freq": 10}],
            "46000",
        )
        self.assertTrue(kmpl.save())
        mock_repo.save_spektr_bloks_batch.assert_called_once()
        mock_repo.get_msk_numbers_batch.assert_called_once_with(["M1", "M2"])
        mock_repo.update_msk_numbers_batch.assert_called_once()
        updated = mock_repo.update_msk_numbers_batch.call_args[0][0]
        self.assertEqual(updated["M1"].count, 0)
        self.assertEqual(updated["M2"].count, 0)
        mock_repo.update_msk_numbers.assert_not_called()

    def test_vectorized_update_msk_numbers_batch_single_case_stmt(self) -> None:
        fake_conn = MagicMock()
        with (
            patch("Spektr_Komplekt.repository.mysql_tx") as mock_tx,
            patch("Spektr_Komplekt.repository.execute_stmt", return_value=3) as mock_exec,
        ):
            mock_tx.return_value.__enter__.return_value = fake_conn
            affected = self.repo.update_msk_numbers_batch({
                "M1": PsiNumbers("1\t2\t"),
                "M2": PsiNumbers("3\t"),
                "M3": PsiNumbers(""),
            })
            self.assertEqual(affected, 3)
            self.assertEqual(mock_exec.call_count, 1)

    def test_vectorized_cancel_close_and_test_msk_rq_batch(self) -> None:
        rq = SpektrRQService()
        rq._tracking_tables_ready = True
        fake_conn = MagicMock()
        with (
            patch.object(rq, "get_closed_msk_set", return_value={"M1", "M2"}),
            patch("Spektr_Komplekt.rq_service.mysql_tx") as mock_tx,
            patch("Spektr_Komplekt.rq_service.execute_stmt", return_value=2) as mock_exec,
            patch("Spektr_Komplekt.rq_service.execute_batch", return_value=2) as mock_batch,
        ):
            mock_tx.return_value.__enter__.return_value = fake_conn
            reopened = rq.cancel_close_msk_rq({"M1": {"MSK": "M1"}, "M2": {"MSK": "M2"}, "M3": {"MSK": "M3"}})
            self.assertTrue(reopened["M1"])
            self.assertTrue(reopened["M2"])
            self.assertFalse(reopened["M3"])
            self.assertEqual(mock_exec.call_count, 1)
            self.assertEqual(mock_batch.call_count, 1)

        with (
            patch.object(rq, "get_closed_msk_set", return_value=set()),
            patch("Spektr_Komplekt.rq_service.execute_batch", return_value=2) as mock_batch,
            patch("Spektr_Komplekt.rq_service.execute_stmt") as mock_exec,
        ):
            res = rq.test_msk_rq({"M1": {"MSK": "M1", "Count": 0}, "M2": {"MSK": "M2", "Count": 0}})
            self.assertTrue(res["M1"])
            self.assertTrue(res["M2"])
            # 1 batch insert в Spektr_MSK_Archive + 1 batch insert в Spektr_Log
            self.assertEqual(mock_batch.call_count, 2)
            mock_exec.assert_not_called()

    def test_get_count_100_uses_top1_query(self) -> None:
        rq = SpektrRQService()
        with (
            patch.object(rq, "get_msk_code", return_value="CODE10"),
            patch(
                "Spektr_Komplekt.rq_service.fetch_one",
                side_effect=[{"good_count": 42}, {"total_written": 5}],
            ) as mock_fetch_one,
        ):
            cnt = rq.get_count_100("МСК-10")
            self.assertEqual(cnt, 37)
            self.assertIn("TOP 1", mock_fetch_one.call_args_list[0][0][1])


if __name__ == "__main__":
    unittest.main()
