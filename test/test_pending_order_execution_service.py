import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import database.action_center_db as action_center_db
import database.auth_db as auth_db
import services.order_router_service as order_router_service
import services.pending_order_execution_service as execution_service
from services.action_center_service import parse_pending_order
from utils.httpx_client import UNANSWERED_ORDER_MESSAGE, watch_for_unanswered_writes


def _configure_execution(monkeypatch, api_type, order_data, broker):
    pending_order = SimpleNamespace(
        status="approved",
        order_data=json.dumps(order_data),
        api_type=api_type,
        user_id="test-user",
    )
    updates = []

    monkeypatch.setattr(
        execution_service,
        "get_pending_order_by_id",
        lambda pending_order_id: pending_order,
    )
    # The execution claim is a conditional UPDATE on the pending_orders row,
    # which this in-memory order does not have. Tests of the claim itself live
    # in test_gthread_strategy_action_center.py.
    monkeypatch.setattr(
        execution_service,
        "claim_pending_order_for_execution",
        lambda pending_order_id: True,
    )
    monkeypatch.setattr(
        execution_service,
        "get_api_key_for_tradingview",
        lambda user_id: "test-api-key",
    )
    monkeypatch.setattr(
        execution_service,
        "get_auth_token",
        lambda user_id: "test-auth-token",
    )
    monkeypatch.setattr(
        execution_service,
        "update_broker_status",
        lambda pending_order_id, broker_order_id, broker_status: updates.append(
            (pending_order_id, broker_order_id, broker_status)
        ),
    )
    def mark_unknown(pending_order_id):
        updates.append((pending_order_id, None, action_center_db.UNKNOWN_OUTCOME))
        return True

    monkeypatch.setattr(execution_service, "mark_broker_outcome_unknown", mark_unknown)

    class AuthQuery:
        def filter_by(self, **kwargs):
            assert kwargs == {"name": "test-user"}
            return self

        def first(self):
            return SimpleNamespace(broker=broker)

    monkeypatch.setattr(auth_db, "Auth", SimpleNamespace(query=AuthQuery()))
    return updates


def _pending_for_display(api_type, order_data):
    return SimpleNamespace(
        id=42,
        user_id="test-user",
        api_type=api_type,
        order_data=json.dumps(order_data),
        status="pending",
        created_at_ist="2026-07-10 12:00:00 IST",
        approved_at_ist=None,
        approved_by=None,
        rejected_at_ist=None,
        rejected_by=None,
        rejected_reason=None,
        broker_order_id=None,
        broker_status=None,
    )


def test_options_multiorder_dispatch_tracks_nested_child_orders(monkeypatch):
    order_data = {
        "strategy": "iron-condor",
        "underlying": "NIFTY",
        "exchange": "NSE_INDEX",
        "expiry_date": "30JUL26",
        "legs": [{"action": "BUY"}, {"action": "SELL"}],
    }
    updates = _configure_execution(monkeypatch, "optionsmultiorder", order_data, "zerodha")

    def fake_place_options_multiorder(**kwargs):
        assert kwargs == {
            "multiorder_data": order_data,
            "api_key": "test-api-key",
            "auth_token": "test-auth-token",
            "broker": "zerodha",
        }
        return (
            True,
            {
                "status": "success",
                "results": [
                    {"status": "success", "orderid": "ORDER-1"},
                    {
                        "status": "success",
                        "split_results": [
                            {"status": "success", "orderid": "ORDER-2"},
                            {"status": "error", "message": "rejected"},
                        ],
                    },
                ],
            },
            200,
        )

    monkeypatch.setitem(
        sys.modules,
        "services.options_multiorder_service",
        SimpleNamespace(place_options_multiorder=fake_place_options_multiorder),
    )

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is True
    assert status_code == 200
    assert response["broker_order_ids"] == ["ORDER-1", "ORDER-2"]
    assert response["broker_order_id"] == "ORDER-1,ORDER-2"
    assert updates == [(42, "ORDER-1,ORDER-2", "partial")]


def test_options_multiorder_rejects_when_no_child_order_was_submitted(monkeypatch):
    updates = _configure_execution(
        monkeypatch,
        "optionsmultiorder",
        {"underlying": "NIFTY", "exchange": "NSE_INDEX", "legs": [{"action": "BUY"}]},
        "zerodha",
    )
    monkeypatch.setitem(
        sys.modules,
        "services.options_multiorder_service",
        SimpleNamespace(
            place_options_multiorder=lambda **kwargs: (
                True,
                {
                    "status": "success",
                    "results": [{"status": "error", "message": "rejected"}],
                },
                200,
            )
        ),
    )

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 502
    assert response["status"] == "error"
    assert response["message"] == "No child orders were submitted successfully"
    assert updates == [(42, None, "rejected")]


@pytest.mark.parametrize("broker", ["dhan", "zerodha"])
def test_place_gtt_dispatch_tracks_trigger_for_pilot_brokers(monkeypatch, broker):
    order_data = {
        "strategy": "gtt-test",
        "trigger_type": "SINGLE",
        "symbol": "RELIANCE",
        "exchange": "NSE",
        "action": "BUY",
        "quantity": 1,
    }
    updates = _configure_execution(monkeypatch, "placegttorder", order_data, broker)

    def fake_place_gtt_order(**kwargs):
        assert kwargs == {
            "order_data": order_data,
            "api_key": "test-api-key",
            "auth_token": "test-auth-token",
            "broker": broker,
        }
        return True, {"status": "success", "trigger_id": "TRIGGER-1"}, 200

    monkeypatch.setattr(
        "services.place_gtt_order_service.place_gtt_order",
        fake_place_gtt_order,
    )

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is True
    assert status_code == 200
    assert response["broker_order_id"] == "TRIGGER-1"
    assert updates == [(42, "TRIGGER-1", "open")]


def test_place_gtt_preserves_capability_failure(monkeypatch):
    updates = _configure_execution(
        monkeypatch,
        "placegttorder",
        {"trigger_type": "SINGLE", "symbol": "RELIANCE"},
        "unsupported",
    )
    monkeypatch.setattr(
        "services.place_gtt_order_service.place_gtt_order",
        lambda **kwargs: (
            False,
            {
                "status": "error",
                "message": "GTT orders are not supported for broker 'unsupported' yet",
            },
            501,
        ),
    )

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 501
    assert "not supported" in response["message"]
    assert updates == [(42, None, "rejected")]


def test_dhan_created_response_is_a_successful_gtt(monkeypatch):
    import services.place_gtt_order_service as gtt_service

    fake_response = SimpleNamespace(status=201)
    fake_broker_module = SimpleNamespace(
        place_gtt_order=lambda order_data, auth_token: (
            fake_response,
            {"orderId": "DHAN-TRIGGER"},
            "DHAN-TRIGGER",
        )
    )
    monkeypatch.setattr(gtt_service, "get_analyze_mode", lambda: False)
    monkeypatch.setattr(gtt_service, "import_broker_gtt_module", lambda broker: fake_broker_module)
    monkeypatch.setattr(gtt_service.bus, "publish", lambda event: None)

    success, response, status_code = gtt_service.place_gtt_order_with_auth(
        {
            "trigger_type": "SINGLE",
            "symbol": "RELIANCE",
            "exchange": "NSE",
            "trigger_price": 100,
        },
        "test-auth-token",
        "dhan",
        {"apikey": "test-api-key"},
    )

    assert success is True
    assert response == {"status": "success", "trigger_id": "DHAN-TRIGGER"}
    assert status_code == 200


def test_only_pilot_brokers_ship_gtt_modules():
    repository_root = Path(__file__).resolve().parents[1]
    brokers = {
        path.parent.parent.name for path in (repository_root / "broker").glob("*/api/gtt_api.py")
    }
    # Angel, Fyers and Upstox joined the Dhan and Zerodha pilot in 6d7f2552.
    # The set is exhaustive on purpose: a broker gaining a gtt_api module by
    # accident should fail here rather than silently start routing GTTs.
    # Rupeezy, Pocketful and IndMoney have their own GTT adapters.
    assert brokers == {
        "angel",
        "dhan",
        "fyers",
        "indmoney",
        "pocketful",
        "rupeezy",
        "upstox",
        "zerodha",
    }


def test_queue_order_remains_successful_when_notification_fails(monkeypatch):
    monkeypatch.setattr(order_router_service, "verify_api_key", lambda api_key: "test-user")
    monkeypatch.setattr(
        order_router_service,
        "create_pending_order",
        lambda user_id, api_type, order_data: 73,
    )
    monkeypatch.setattr(
        order_router_service,
        "emit_from_any_thread",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("socket unavailable")),
    )

    success, response, status_code = order_router_service.queue_order(
        "test-api-key",
        {"strategy": "test", "apikey": "test-api-key"},
        "placeorder",
    )

    assert success is True
    assert status_code == 200
    assert response["pending_order_id"] == 73


def test_action_center_parses_options_multiorder_summary():
    parsed = parse_pending_order(
        _pending_for_display(
            "optionsmultiorder",
            {
                "strategy": "iron-condor",
                "underlying": "NIFTY",
                "exchange": "NSE_INDEX",
                "legs": [
                    {"action": "BUY", "quantity": 50, "product": "NRML"},
                    {"action": "SELL", "quantity": 50, "product": "NRML"},
                ],
            },
        )
    )

    assert parsed["symbol"] == "NIFTY (2 legs)"
    assert parsed["action"] == "MULTI"
    assert parsed["quantity"] == 100
    assert parsed["product_type"] == "NRML"


def test_action_center_parses_gtt_summary():
    parsed = parse_pending_order(
        _pending_for_display(
            "placegttorder",
            {
                "strategy": "gtt-test",
                "trigger_type": "OCO",
                "symbol": "RELIANCE",
                "exchange": "NSE",
                "action": "SELL",
                "quantity": 1,
                "price": 100,
                "triggerprice_sl": 95,
                "triggerprice_tg": 110,
                "pricetype": "LIMIT",
                "product": "CNC",
            },
        )
    )

    assert parsed["symbol"] == "RELIANCE"
    assert parsed["action"] == "SELL"
    assert parsed["trigger_price"] == "95 / 110"
    assert parsed["product_type"] == "CNC"



def test_place_order_unanswered_write_does_not_claim_unknown_after_confirmed_update(monkeypatch):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service

    confirmed = SimpleNamespace(status="approved", broker_status="open")
    monkeypatch.setattr(execution_service, "get_pending_order_by_id", lambda _: confirmed)
    monkeypatch.setattr(execution_service, "mark_broker_outcome_unknown", lambda _: False)

    def place_order_with_lost_response(**kwargs):
        with watch_for_unanswered_writes() as unanswered:
            unanswered.append("POST broker.example")
        return False, {"status": "error", "message": "response lost"}, 502

    monkeypatch.setattr(place_order_service, "place_order", place_order_with_lost_response)

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 502
    assert "broker_outcome_unknown" not in response
    assert "could not persist its unresolved state" in response["message"]
    assert confirmed.broker_status == "open"
    assert updates == []


def test_place_order_unanswered_write_recognizes_already_persisted_unknown(monkeypatch):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service

    already_unknown = SimpleNamespace(
        status="approved", broker_status=action_center_db.UNKNOWN_OUTCOME
    )
    monkeypatch.setattr(execution_service, "get_pending_order_by_id", lambda _: already_unknown)
    monkeypatch.setattr(execution_service, "mark_broker_outcome_unknown", lambda _: False)

    def place_order_with_lost_response(**kwargs):
        with watch_for_unanswered_writes() as unanswered:
            unanswered.append("POST broker.example")
        return False, {"status": "error", "message": "response lost"}, 502

    monkeypatch.setattr(place_order_service, "place_order", place_order_with_lost_response)

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 502
    assert response["broker_outcome_unknown"] is True
    assert response["message"] == UNANSWERED_ORDER_MESSAGE
    assert updates == []


def test_place_order_unanswered_write_persists_unknown_outcome(monkeypatch):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service

    def place_order_with_nested_watch(**kwargs):
        with watch_for_unanswered_writes() as unanswered:
            unanswered.append("POST broker.example")
        return False, {"status": "error", "message": "adapter reported an error"}, 502

    monkeypatch.setattr(place_order_service, "place_order", place_order_with_nested_watch)

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 502
    assert response == {
        "status": "error",
        "message": UNANSWERED_ORDER_MESSAGE,
        "broker_outcome_unknown": True,
    }
    assert updates == [(42, None, action_center_db.UNKNOWN_OUTCOME)]


@pytest.mark.parametrize("failure", ["broker_busy", "internal"])
def test_place_order_transport_evidence_survives_later_service_exception(monkeypatch, failure):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service
    from utils.broker_backpressure import BrokerBusyError

    def raise_after_unanswered_write(**kwargs):
        with watch_for_unanswered_writes() as unanswered:
            unanswered.append("POST broker.example")
        if failure == "broker_busy":
            raise BrokerBusyError("a subsequent broker operation was refused")
        raise RuntimeError("failure after the broker write")

    monkeypatch.setattr(place_order_service, "place_order", raise_after_unanswered_write)

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 502
    assert response == {
        "status": "error",
        "message": UNANSWERED_ORDER_MESSAGE,
        "broker_outcome_unknown": True,
    }
    assert updates == [(42, None, action_center_db.UNKNOWN_OUTCOME)]


@pytest.mark.parametrize("status_code", [400, 403, 404, 501, 502])
def test_place_order_definite_refusal_remains_rejected(monkeypatch, status_code):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service

    monkeypatch.setattr(
        place_order_service,
        "place_order",
        lambda **kwargs: (
            False,
            {"status": "error", "message": "definite refusal"},
            status_code,
        ),
    )

    success, response, returned_status = execution_service.execute_approved_order(42)

    assert success is False
    assert returned_status == status_code
    assert response["message"] == "definite refusal"
    assert updates == [(42, None, "rejected")]


def test_place_order_pre_send_pacer_refusal_still_returns_to_pending(monkeypatch):
    updates = _configure_execution(
        monkeypatch, "placeorder", {"symbol": "SBIN", "exchange": "NSE"}, "zerodha"
    )
    from services import place_order_service

    class RefusedBeforeSend:
        refused = True

        def start(self):
            return self

        def stop(self):
            return None

    returned = []
    monkeypatch.setattr(execution_service, "RefusalRecorder", RefusedBeforeSend)
    monkeypatch.setattr(
        execution_service,
        "return_approved_order_to_pending",
        lambda pending_order_id, broker_status: returned.append(
            (pending_order_id, broker_status)
        ) or True,
    )
    monkeypatch.setattr(
        place_order_service,
        "place_order",
        lambda **kwargs: (
            False,
            {"status": "error", "message": "broker request queue is busy"},
            429,
        ),
    )

    success, response, status_code = execution_service.execute_approved_order(42)

    assert success is False
    assert status_code == 429
    assert response[execution_service.RETURNED_TO_PENDING] is True
    assert returned == [(42, execution_service.SUBMITTING)]
    assert updates == []
