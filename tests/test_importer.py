import os
import tempfile
import unittest
from pathlib import Path

import database
import importer
from database import get_connection, init_db
from importer import parse_flex_xml, run_import


REAL_ACTIVITY_SHAPE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<FlexQueryResponse queryName="Activity" type="AF">
  <FlexStatements count="2">
    <FlexStatement accountId="U1111111" acctAlias="Primary">
      <Trades>
        <Trade
          assetCategory="OPT"
          symbol="SPY 260404C00520000"
          underlyingSymbol="SPY"
          buySell="BUY"
          quantity="2"
          tradePrice="4.25"
          tradeDate="20260329"
          dateTime="20260329;145842"
          orderTime="20260329;145700"
          ibCommission="-1.50"
          taxes="-0.25"
          currency="USD"
          exchange="CBOE"
          conid="12345"
          ibExecID="EXEC-PRIMARY"
          tradeID="TRADE-PRIMARY"
          transactionID="TX-PRIMARY"
          ibOrderID="ORDER-PRIMARY"
          brokerageOrderID="BROKER-PRIMARY"
          orderReference="spread-42"
        />
      </Trades>
    </FlexStatement>
    <FlexStatement accountId="U2222222" acctAlias="Secondary">
      <Trades>
        <Trade
          assetCategory="STK"
          symbol="QQQ"
          underlyingSymbol="QQQ"
          buySell="SELL"
          quantity="-10"
          tradePrice="525.50"
          tradeDate="20260329"
          dateTime="20260329;150001"
          orderTime="20260329;145955"
          ibCommission="-0.75"
          taxes="0"
          currency="USD"
          exchange="NASDAQ"
          conid="67890"
          ibExecID="EXEC-SECONDARY"
          tradeID="TRADE-SECONDARY"
          transactionID="TX-SECONDARY"
          ibOrderID="ORDER-SECONDARY"
        />
      </Trades>
    </FlexStatement>
  </FlexStatements>
</FlexQueryResponse>
"""


class ImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "trade_journal.db")
        self.raw_dir = os.path.join(self.tmpdir.name, "raw_imports")

        os.environ["TJ_DB_PATH"] = self.db_path
        os.environ["TJ_RAW_DIR"] = self.raw_dir
        database.DB_PATH = self.db_path
        importer.RAW_DIR = self.raw_dir
        init_db()

    def tearDown(self) -> None:
        os.environ.pop("TJ_DB_PATH", None)
        os.environ.pop("TJ_RAW_DIR", None)
        self.tmpdir.cleanup()

    def test_parse_real_activity_trade_attributes(self) -> None:
        fills = parse_flex_xml(REAL_ACTIVITY_SHAPE_XML)

        self.assertEqual(2, len(fills))
        primary = fills[0]
        self.assertEqual("TRADE-PRIMARY", primary["broker_execution_id"])
        self.assertEqual("ORDER-PRIMARY", primary["broker_order_id"])
        self.assertEqual("spread-42", primary["order_reference"])
        self.assertEqual("2026-03-29T14:58:42", primary["execution_timestamp"])
        self.assertEqual(1.5, primary["commission"])
        self.assertEqual(0.0, primary["fees"])

    def test_parse_preserves_account_partitioning(self) -> None:
        fills = parse_flex_xml(REAL_ACTIVITY_SHAPE_XML)

        self.assertEqual(
            ["U1111111", "U2222222"],
            [fill["broker_account_id"] for fill in fills],
        )
        self.assertEqual(
            ["Primary", "Secondary"],
            [fill["broker_account_name"] for fill in fills],
        )
        self.assertEqual(["BUY", "SELL"], [fill["side"] for fill in fills])

    def test_run_import_archives_raw_xml_and_rejects_duplicate(self) -> None:
        first = run_import(query_id="fixture", xml_text=REAL_ACTIVITY_SHAPE_XML)
        second = run_import(query_id="fixture", xml_text=REAL_ACTIVITY_SHAPE_XML)

        self.assertEqual("success", first["status"])
        self.assertEqual(2, first["fills"])
        self.assertEqual("duplicate", second["status"])
        self.assertEqual(first["raw_file"], second["raw_file"])
        self.assertEqual(
            REAL_ACTIVITY_SHAPE_XML,
            Path(first["raw_file"]).read_text(encoding="utf-8"),
        )

        conn = get_connection()
        try:
            statuses = [
                row["status"]
                for row in conn.execute("SELECT status FROM imports ORDER BY id")
            ]
            stored_accounts = [
                row["broker_account_id"]
                for row in conn.execute(
                    "SELECT broker_account_id FROM fills ORDER BY id"
                )
            ]
        finally:
            conn.close()

        self.assertEqual(["success", "duplicate"], statuses)
        self.assertEqual(["U1111111", "U2222222"], stored_accounts)


if __name__ == "__main__":
    unittest.main()
