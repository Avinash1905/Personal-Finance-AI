"""Unit tests for multi-format statement ingestion and transaction deduplication."""

from __future__ import annotations

import csv
from decimal import Decimal
import hashlib
import io
import re
from typing import Dict, List, Set


def parse_csv_statement(raw: str) -> List[Dict[str, str]]:
    reader = csv.DictReader(io.StringIO(raw.strip()))
    return [
        {
            "date": row["Date"].strip(),
            "merchant": row["Description"].strip(),
            "amount": str(Decimal(row["Amount"].strip().replace(",", ""))),
        }
        for row in reader
    ]


def parse_ofx_transactions(raw: str) -> List[Dict[str, str]]:
    blocks = re.findall(r"<STMTTRN>(.*?)</STMTTRN>", raw, flags=re.DOTALL | re.IGNORECASE)
    rows: List[Dict[str, str]] = []
    for block in blocks:
        dt = re.search(r"<DTPOSTED>(\d{8})", block)
        amt = re.search(r"<TRNAMT>([+-]?\d+(?:\.\d+)?)", block)
        name = re.search(r"<NAME>([^\r\n<]+)", block)
        if dt and amt and name:
            d = dt.group(1)
            rows.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "amount": amt.group(1), "merchant": name.group(1).strip()})
    return rows


def parse_qif(raw: str) -> List[Dict[str, str]]:
    records: List[Dict[str, str]] = []
    current: Dict[str, str] = {}
    for line in raw.strip().splitlines():
        if line == "^":
            if current:
                records.append(current)
                current = {}
        elif line.startswith("D"):
            current["date"] = line[1:].strip()
        elif line.startswith("T"):
            current["amount"] = line[1:].strip()
        elif line.startswith("P"):
            current["merchant"] = line[1:].strip()
    return records


def parse_mt940_lines(raw: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    for match in re.finditer(r":61:(\d{6})([CD])(\d+,\d{2})", raw):
        yymmdd, sign, amt_eu = match.groups()
        amount = ("-" if sign == "D" else "") + amt_eu.replace(",", ".")
        rows.append({"date": f"20{yymmdd[:2]}-{yymmdd[2:4]}-{yymmdd[4:6]}", "amount": amount})
    return rows


def deduplicate(rows: List[Dict[str, str]]) -> List[Dict[str, str]]:
    seen: Set[str] = set()
    unique: List[Dict[str, str]] = []
    for row in rows:
        key = f"{row['date']}|{row['merchant'].lower()}|{Decimal(row['amount']):.2f}"
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        if digest not in seen:
            seen.add(digest)
            unique.append(row)
    return unique


def test_csv_parsing_handles_commas() -> None:
    payload = "Date,Description,Amount\n2025-03-01,ACME PAYROLL,\"5,200.00\"\n2025-03-02,WHOLE FOODS,-84.15\n"
    rows = parse_csv_statement(payload)
    assert len(rows) == 2
    assert rows[0]["amount"] == "5200.00"
    assert rows[1]["merchant"] == "WHOLE FOODS"


def test_ofx_sgml_extraction() -> None:
    ofx = (
        "<BANKTRANLIST><STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20250304<TRNAMT>-42.50"
        "<NAME>COFFEE SHOP</STMTTRN><STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20250305"
        "<TRNAMT>1200.00<NAME>DIRECT DEP</STMTTRN></BANKTRANLIST>"
    )
    rows = parse_ofx_transactions(ofx)
    assert rows == [
        {"date": "2025-03-04", "amount": "-42.50", "merchant": "COFFEE SHOP"},
        {"date": "2025-03-05", "amount": "1200.00", "merchant": "DIRECT DEP"},
    ]


def test_qif_and_mt940_parsing() -> None:
    qif = "!Type:Bank\nD03/10/2025\nT-19.99\nPStreaming Co\n^\n"
    assert parse_qif(qif) == [{"date": "03/10/2025", "amount": "-19.99", "merchant": "Streaming Co"}]
    mt940 = ":20:STMT\n:61:250311D125,40NTRFNONREF\n:61:250312C500,00NTRFNONREF\n"
    assert parse_mt940_lines(mt940) == [
        {"date": "2025-03-11", "amount": "-125.40"},
        {"date": "2025-03-12", "amount": "500.00"},
    ]


def test_deduplication_suppresses_exact_replays() -> None:
    rows = [
        {"date": "2025-03-04", "merchant": "Whole Foods", "amount": "-84.15"},
        {"date": "2025-03-04", "merchant": "whole foods", "amount": "-84.15"},
        {"date": "2025-03-05", "merchant": "Whole Foods", "amount": "-84.15"},
    ]
    assert len(deduplicate(rows)) == 2
