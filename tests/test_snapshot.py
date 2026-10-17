"""Saved records must remain offline and bound to the supplied documents."""

import hashlib
import json
import socket
from pathlib import Path
from decimal import Decimal

import pytest

from src import run_cli, snapshot


@pytest.fixture
def saved(tmp_path):
    folder = tmp_path / "documents"
    folder.mkdir()
    text = "Garden Studio booked for two nights.\nGarden Studio 123.00 per room per night"
    (folder / "example.txt").write_text(text)
    data = {
        "version": 1, "origin": "manual",
        "documents": {"example.txt": hashlib.sha256(text.encode()).hexdigest()},
        "extraction": {
            "operational_quotation": {"travellers": 2, "services": [{
                "date": "2029-03-01", "category": "accommodation",
                "description": "Garden Studio", "count": 1,
                "check_in": "2029-03-01", "check_out": "2029-03-03",
                "quote": "Garden Studio booked for two nights."
            }]},
            "rate_pack": {"currency": "USD", "rates": [{
                "item": "Garden Studio", "amount_text": "123.00",
                "unit": "per room per night", "quote": "Garden Studio 123.00 per room per night"
            }]}
        }
    }
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(data))
    return folder, path, data


def test_snapshot_costs_without_graph_cache_or_network(saved, tmp_path, monkeypatch):
    folder, path, _ = saved

    def forbidden(*args, **kwargs):
        raise AssertionError("The snapshot must not enter the graph or network")

    monkeypatch.setattr(run_cli.graph, "run", forbidden)
    monkeypatch.setattr(socket, "socket", forbidden)
    output = tmp_path / "result.json"
    assert run_cli.main([str(folder), "--snapshot", str(path), "--out", str(output)]) == 0
    assert json.loads(output.read_text())["lines"][0]["line_total"]["value"] == 246


@pytest.mark.parametrize("change", ["changed", "missing", "extra"])
def test_snapshot_rejects_changed_source_set(saved, change):
    folder, path, _ = saved
    if change == "missing":
        (folder / "example.txt").unlink()
    elif change == "extra":
        (folder / "extra.txt").write_text("An added document")
    else:
        (folder / "example.txt").write_text("Different document")
    with pytest.raises(ValueError, match="hashes"):
        snapshot.run(path, folder)


@pytest.mark.parametrize("quote", ["", "A nonexistent room 123.00"])
def test_snapshot_rejects_empty_or_untraceable_quotes(saved, quote):
    folder, path, data = saved
    data["extraction"]["rate_pack"]["rates"][0]["quote"] = quote
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="quote"):
        snapshot.run(path, folder)


def test_failed_snapshot_does_not_overwrite_output(saved, tmp_path):
    folder, path, _ = saved
    path.write_text("{}")
    output = tmp_path / "result.json"
    output.write_text("previous result")
    assert run_cli.main([str(folder), "--snapshot", str(path), "--out", str(output)]) == 1
    assert output.read_text() == "previous result"


def test_snapshot_cannot_silently_refresh_from_a_model(saved):
    folder, path, _ = saved
    with pytest.raises(SystemExit) as error:
        run_cli.main([str(folder), "--snapshot", str(path), "--refresh"])
    assert error.value.code == 2


def test_snapshot_rejects_misspelled_nested_fields(saved):
    folder, path, data = saved
    service = data["extraction"]["operational_quotation"]["services"][0]
    service["checkin"] = service.pop("check_in")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="checkin"):
        snapshot.run(path, folder)


def test_snapshot_rejects_output_validation_warnings(saved):
    folder, path, data = saved
    booking = data["extraction"]["operational_quotation"]
    booking.update(travel_start="2029-03-01", travel_end="2029-03-04")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="accommodation covers"):
        snapshot.run(path, folder)


def test_public_demo_reproduces_the_reviewed_output_without_network(monkeypatch):
    root = Path(__file__).resolve().parents[1]

    def forbidden(*args, **kwargs):
        raise AssertionError("The public demo must not use the network")

    monkeypatch.setattr(socket, "socket", forbidden)
    state = snapshot.run(root / "samples/extraction.json", root / "samples/documents")
    assert state.report == {"ok": True, "errors": [], "warnings": []}
    quotation = state.quotation
    assert len(quotation.lines) == 15
    assert len(quotation.needs_review) == 8
    # Independent arithmetic: six firm charges, four reviewed point estimates,
    # and two possible totals for the seasonal chalet booking.
    assert quotation.totals.resolved == Decimal("10045")
    assert quotation.totals.low == Decimal("14360")
    assert quotation.totals.high == Decimal("14610")
    assert quotation.totals.unpriced_lines == 3
    lines = {line.id: line for line in quotation.lines}
    assert lines["L07"].quantity == 12  # four travelers, three nights
    assert lines["L10"].quantity == 8   # four travelers, two nights
    assert {o.value for o in lines["L06"].line_total.options} == {Decimal("2460"), Decimal("2710")}
    committed = json.loads((root / "output/sample-quotation.json").read_text())
    assert quotation.to_json_dict() == committed
