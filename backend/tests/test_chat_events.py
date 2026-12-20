import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask
from pymongo.errors import DuplicateKeyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import routes
from permission_fixtures import configure_role_permissions


class ChatEventTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = "test-only-secret"
        self.socketio = Mock()
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.actor = {
            "_id": ObjectId(),
            "username": "event-admin",
            "points": 100,
            "banned": False,
        }
        self.users = Mock()
        self.ranks = Mock()
        self.permissions = Mock()
        self.events = Mock()
        self.transactions = Mock()
        self.chat = Mock()
        self.users.find_one.return_value = self.actor
        self.users.find_one_and_update.return_value = None
        self.events.find_one_and_update.return_value = None
        self.transactions.find_one.return_value = None
        self.patches = [
            patch.object(routes, "colusers", self.users),
            patch.object(routes, "colranks", self.ranks),
            patch.object(routes, "colpermissions", self.permissions),
            patch.object(routes, "colchatevents", self.events),
            patch.object(routes, "colpointtransactions", self.transactions),
            patch.object(routes, "colchat", self.chat),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.roles, _permissions = configure_role_permissions(
            routes,
            self.ranks,
            self.permissions,
        )
        self._set_admin()
        self.addCleanup(self._stop_patches)

    def _set_admin(self):
        role = next(role for role in self.roles if role["rank"] == "Admin")
        self.actor["rank_id"] = role["_id"]
        with self.client.session_transaction() as session:
            session["user_id"] = str(self.actor["_id"])
            session["admin_user_id"] = str(self.actor["_id"])

    def _stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def test_non_admin_cannot_create_event(self):
        self.actor["rank_id"] = next(
            role["_id"] for role in self.roles if role["rank"] == "User"
        )
        with self.client.session_transaction() as session:
            session.pop("admin_user_id", None)

        response = self.client.post(
            "/chat-events",
            json={
                "kind": "poll",
                "question": "Pick one",
                "choices": ["A", "B"],
            },
        )

        self.assertEqual(response.status_code, 403)
        self.events.insert_one.assert_not_called()

    def test_moderator_can_create_poll_and_log_creation(self):
        moderator = next(role for role in self.roles if role["rank"] == "Moderator")
        self.actor["rank_id"] = moderator["_id"]
        with self.client.session_transaction() as session:
            session.pop("admin_user_id", None)

        response = self.client.post(
            "/chat-events",
            json={
                "kind": "poll",
                "question": "Choose a color",
                "choices": ["Red", "Blue"],
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            self.chat.insert_one.call_args.args[0]["message"],
            'Poll was created: "Choose a color"',
        )

    def test_single_choice_poll_allows_more_than_two_answers(self):
        response = self.client.post(
            "/chat-events",
            json={
                "kind": "poll",
                "question": "Choose a color",
                "choices": ["Red", "Blue", "Green"],
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertFalse(self.events.insert_one.call_args.args[0]["multiple_choice"])

    def test_multi_choice_requires_more_than_two_answer_options(self):
        response = self.client.post(
            "/chat-events",
            json={
                "kind": "poll",
                "question": "Choose",
                "choices": ["A", "B"],
                "multiple_choice": True,
            },
        )

        self.assertEqual(response.status_code, 400)
        self.events.insert_one.assert_not_called()

    def test_multi_choice_poll_accepts_multiple_selected_choices(self):
        event_id = ObjectId()
        now = datetime.now(timezone.utc)
        event = {
            "_id": event_id,
            "kind": "poll",
            "multiple_choice": True,
            "status": "active",
            "expires_at": now + timedelta(seconds=60),
            "created_at": now,
            "choices": [
                {"id": "a", "label": "A"},
                {"id": "b", "label": "B"},
                {"id": "c", "label": "C"},
            ],
            "votes": [],
            "stakes": [],
        }
        self.events.find_one.return_value = event
        self.events.find_one_and_update.return_value = {
            **event,
            "votes": [{"user_id": self.actor["_id"], "choice_ids": ["a", "c"]}],
        }

        response = self.client.post(
            f"/chat-events/{event_id}/vote",
            json={"choice_ids": ["a", "c"]},
        )

        self.assertEqual(response.status_code, 200)
        vote = self.events.find_one_and_update.call_args.args[1]["$push"]["votes"]
        self.assertEqual(vote["choice_ids"], ["a", "c"])
        self.assertNotIn("choice_id", vote)

    def test_multi_choice_poll_rejects_empty_or_invalid_selections(self):
        event_id = ObjectId()
        now = datetime.now(timezone.utc)
        self.events.find_one.return_value = {
            "_id": event_id,
            "kind": "poll",
            "multiple_choice": True,
            "status": "active",
            "expires_at": now + timedelta(seconds=60),
            "choices": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
            "votes": [],
            "stakes": [],
        }

        for choice_ids in ([], ["missing"], ["a", "a"], [{"invalid": True}]):
            with self.subTest(choice_ids=choice_ids):
                response = self.client.post(
                    f"/chat-events/{event_id}/vote",
                    json={"choice_ids": choice_ids},
                )
                self.assertEqual(response.status_code, 400)

        self.events.find_one_and_update.assert_not_called()

    def test_poll_end_message_formats_ties(self):
        event = {
            "question": "Choose",
            "choices": [
                {"id": "a", "label": "Alpha"},
                {"id": "b", "label": "Beta"},
                {"id": "c", "label": "Gamma"},
            ],
            "votes": [
                {"choice_id": "a"},
                {"choice_id": "b"},
                {"choice_id": "c"},
                {"choice_id": "a"},
                {"choice_id": "b"},
            ],
        }

        self.assertEqual(
            routes.poll_end_message(event),
            'Poll "Choose" ended with draw between "Alpha" and "Beta" with 2 votes each.',
        )

    def test_bet_end_message_reports_distributed_pool(self):
        event = {
            "question": "Will it happen?",
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "stakes": [
                {"choice_id": "yes", "amount": 10_000, "state": "placed"},
                {"choice_id": "no", "amount": 9_000, "state": "placed"},
            ],
            "settlement": {
                "outcome": "yes",
                "void": False,
                "credits": [{"amount": 19_000}],
            },
        }

        self.assertEqual(
            routes.bet_end_message(event),
            'Bet "Will it happen?" ended with: "Yes". Total points in the bet: 19 000. Total points won: 9 000.',
        )

    def test_chat_event_log_deduplicates_retries(self):
        event = {"_id": ObjectId()}
        self.chat.insert_one.side_effect = [
            None,
            DuplicateKeyError("log already exists"),
        ]

        first = routes.emit_chat_event_log(event, "created", "Poll created", self.socketio)
        retry = routes.emit_chat_event_log(event, "created", "Poll created", self.socketio)

        self.assertTrue(first)
        self.assertTrue(retry)
        self.assertEqual(self.chat.insert_one.call_count, 2)
        self.socketio.emit.assert_called_once_with(
            "chat_message",
            {"system": True, "message": "Poll created"},
        )

    def test_bet_rejects_multiple_choice_and_non_two_outcomes(self):
        self._set_admin()
        multiple = self.client.post(
            "/chat-events",
            json={
                "kind": "bet",
                "question": "Will it happen?",
                "choices": ["Yes", "No"],
                "multiple_choice": True,
            },
        )
        invalid_count = self.client.post(
            "/chat-events",
            json={
                "kind": "bet",
                "question": "Will it happen?",
                "choices": ["Yes", "No", "Maybe"],
            },
        )

        self.assertEqual(multiple.status_code, 400)
        self.assertEqual(invalid_count.status_code, 400)
        self.events.insert_one.assert_not_called()

    def test_duplicate_active_bet_is_rejected_by_unique_index(self):
        self._set_admin()
        self.events.insert_one.side_effect = DuplicateKeyError("active bet exists")

        response = self.client.post(
            "/chat-events",
            json={
                "kind": "bet",
                "question": "Will it happen?",
                "choices": ["Yes", "No"],
            },
        )

        self.assertEqual(response.status_code, 409)
        self.events.insert_one.assert_called_once()

    def test_vote_uses_atomic_single_vote_condition(self):
        event_id = ObjectId()
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=60)
        self.events.find_one.return_value = {
            "_id": event_id,
            "kind": "poll",
            "status": "active",
            "expires_at": expires_at,
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "created_at": datetime.now(timezone.utc),
            "votes": [],
            "stakes": [],
        }

        response = self.client.post(
            f"/chat-events/{event_id}/vote",
            json={"choice_id": "yes"},
        )

        self.assertEqual(response.status_code, 409)
        query = self.events.find_one_and_update.call_args.args[0]
        self.assertEqual(query["votes.user_id"], {"$ne": self.actor["_id"]})
        self.assertGreater(query["expires_at"]["$gt"], datetime.now(timezone.utc) - timedelta(seconds=2))

    def test_expired_vote_is_rejected(self):
        event_id = ObjectId()
        self.events.find_one.return_value = {
            "_id": event_id,
            "kind": "poll",
            "status": "active",
            "expires_at": datetime.now(timezone.utc) - timedelta(seconds=1),
            "choices": [{"id": "yes", "label": "Yes"}],
            "created_at": datetime.now(timezone.utc),
            "votes": [],
            "stakes": [],
        }
        with patch.object(routes, "expire_chat_events") as expire:
            response = self.client.post(
                f"/chat-events/{event_id}/vote",
                json={"choice_id": "yes"},
            )

        self.assertEqual(response.status_code, 409)
        expire.assert_called_once()
        self.events.find_one_and_update.assert_not_called()

    def test_stake_debit_is_conditional_and_rejected_without_balance(self):
        event_id = ObjectId()
        self.actor["points"] = 4
        self.events.find_one.return_value = {
            "_id": event_id,
            "kind": "bet",
            "status": "active",
            "expires_at": datetime.now(timezone.utc) + timedelta(seconds=60),
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "created_at": datetime.now(timezone.utc),
            "votes": [],
            "stakes": [],
        }
        self.events.find_one_and_update.return_value = {
            **self.events.find_one.return_value,
            "stakes": [{
                "user_id": self.actor["_id"],
                "choice_id": "yes",
                "amount": 5,
                "request_id": "e4d68b34-f3ab-4b54-a93a-a57cde51381d",
                "state": "pending",
                "created_at": datetime.now(timezone.utc),
            }],
        }
        request_id = "e4d68b34-f3ab-4b54-a93a-a57cde51381d"

        response = self.client.post(
            f"/chat-events/{event_id}/stake",
            json={"choice_id": "yes", "amount": 5, "request_id": request_id},
        )

        self.assertEqual(response.status_code, 402)
        debit_query, debit_update = self.users.find_one_and_update.call_args.args[:2]
        self.assertEqual(debit_query["$expr"]["$gte"][1], 5)
        self.assertIn("pending_point_operation", debit_query["$or"][0])
        self.assertEqual(debit_update[0]["$set"]["pending_point_operation"],
                         routes.chat_event_transaction_id(event_id, self.actor["_id"], "stake"))
        self.events.update_one.assert_called_once()

    def test_duplicate_stake_retry_does_not_debit_again(self):
        event_id = ObjectId()
        request_id = "e4d68b34-f3ab-4b54-a93a-a57cde51381d"
        self.events.find_one.return_value = {
            "_id": event_id,
            "kind": "bet",
            "status": "active",
            "expires_at": datetime.now(timezone.utc) + timedelta(seconds=60),
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "created_at": datetime.now(timezone.utc),
            "votes": [],
            "stakes": [{
                "user_id": self.actor["_id"],
                "choice_id": "yes",
                "amount": 5,
                "request_id": request_id,
                "state": "placed",
            }],
        }

        response = self.client.post(
            f"/chat-events/{event_id}/stake",
            json={"choice_id": "yes", "amount": 5, "request_id": request_id},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["duplicate"])
        self.users.find_one_and_update.assert_not_called()
        self.events.find_one_and_update.assert_not_called()

    def test_point_delta_stages_atomic_balance_and_signed_ledger_journal(self):
        request_id = str(uuid.uuid4())
        updated_user = {
            **self.actor,
            "points": 93,
            "pending_point_operation": request_id,
            "pending_point_transactions": [{
                "request_id": request_id,
                "action_type": "bet_stake",
                "amount": -7,
                "balance_after": 93,
            }],
        }
        self.users.find_one_and_update.return_value = updated_user
        with (
            patch.object(routes, "flush_pending_point_transactions") as flush,
            patch.object(routes, "_clear_pending_point_operation") as clear_pending,
        ):
            applied, reason = routes.apply_chat_event_point_delta(
                self.actor["_id"],
                request_id,
                "bet_stake",
                -7,
                ObjectId(),
            )

        self.assertTrue(applied)
        self.assertEqual(reason, "applied")
        query, update = self.users.find_one_and_update.call_args.args[:2]
        self.assertEqual(query["$expr"]["$gte"][1], 7)
        self.assertEqual(update[0]["$set"]["pending_point_operation"], request_id)
        transaction = update[0]["$set"]["pending_point_transactions"]["$concatArrays"][1][0]
        self.assertEqual(transaction["action_type"], "bet_stake")
        self.assertEqual(transaction["amount"], -7)
        self.assertEqual(transaction["balance_after"], update[0]["$set"]["points"])
        flush.assert_called_once_with(updated_user)
        clear_pending.assert_called_once_with(self.actor["_id"], request_id)

    def test_settlement_uses_proportional_credits_and_is_resumable(self):
        event_id = ObjectId()
        winner_a = ObjectId("000000000000000000000001")
        winner_b = ObjectId("000000000000000000000002")
        loser = ObjectId("000000000000000000000003")
        event = {
            "_id": event_id,
            "kind": "bet",
            "status": "closed",
            "question": "Will it happen?",
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "stakes": [
                {"user_id": winner_a, "choice_id": "yes", "amount": 10, "state": "placed"},
                {"user_id": winner_b, "choice_id": "yes", "amount": 20, "state": "placed"},
                {"user_id": loser, "choice_id": "no", "amount": 9, "state": "placed"},
            ],
        }
        settling = {
            **event,
            "status": "settling",
            "settlement": {
                "outcome": "yes",
                "void": False,
                "state": "processing",
                "credits": [
                    {"user_id": winner_a, "amount": 13},
                    {"user_id": winner_b, "amount": 26},
                ],
            },
        }
        completed = {
            **settling,
            "status": "resolved",
            "settlement": {**settling["settlement"], "state": "applied"},
        }
        self.events.find_one_and_update.side_effect = [settling, completed]
        with patch.object(routes, "apply_chat_event_point_delta", return_value=(True, "applied")) as apply:
            result, status = routes.settle_bet_event(event, "yes", self.socketio)

        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(
            [call.args[3] for call in apply.call_args_list],
            [13, 26],
        )
        self.assertEqual(self.events.find_one_and_update.call_count, 2)

    def test_rollback_reverses_only_recorded_settlement_credits(self):
        event_id = ObjectId()
        winner = ObjectId()
        event = {
            "_id": event_id,
            "kind": "bet",
            "status": "resolved",
            "settlement": {
                "outcome": "yes",
                "state": "applied",
                "credits": [{"user_id": winner, "amount": 19}],
            },
        }
        rolling_back = {
            **event,
            "status": "rolling_back",
            "settlement": {**event["settlement"], "state": "rolling_back"},
        }
        rolled_back = {
            **rolling_back,
            "status": "rolled_back",
            "settlement": {**rolling_back["settlement"], "state": "rolled_back"},
        }
        self.events.find_one_and_update.side_effect = [rolling_back, rolled_back]
        with patch.object(routes, "apply_chat_event_point_delta", return_value=(True, "applied")) as apply:
            result, status = routes.rollback_bet_event(event, self.socketio)

        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "rolled_back")
        self.assertEqual(apply.call_args.args[3], -19)

    def test_rollback_route_logs_returned_points(self):
        event_id = ObjectId()
        event = {
            "_id": event_id,
            "kind": "bet",
            "question": "Example bet",
            "choices": [],
            "status": "rolled_back",
            "settlement": {"state": "rolled_back"},
        }
        with (
            patch.object(routes, "latest_chat_bet_settlement", return_value=event),
            patch.object(routes, "rollback_bet_event", return_value=(event, 200)),
            patch.object(routes, "emit_chat_event_log") as emit_log,
            patch.object(routes, "serialize_chat_event", return_value={}),
        ):
            response = self.client.post(f"/admin/chat-events/{event_id}/rollback")

        self.assertEqual(response.status_code, 200)
        emit_log.assert_called_once_with(
            event,
            "rolled_back",
            "The previous bet was rolled back. Points have been returned",
            self.socketio,
        )

    def test_resolved_bet_cannot_be_settled_a_second_time(self):
        event = {
            "_id": ObjectId(),
            "kind": "bet",
            "status": "resolved",
            "settlement": {"outcome": "yes", "state": "applied"},
        }
        with patch.object(routes, "apply_chat_event_point_delta") as apply:
            result, status = routes.settle_bet_event(event, "yes", self.socketio)

        self.assertIsNone(result)
        self.assertEqual(status, 409)
        apply.assert_not_called()

    def test_non_admin_cannot_resolve_bet(self):
        self.actor["rank_id"] = next(
            role["_id"] for role in self.roles if role["rank"] == "User"
        )
        event_id = ObjectId()
        with self.client.session_transaction() as session:
            session.pop("admin_user_id", None)

        response = self.client.post(
            f"/admin/chat-events/{event_id}/resolve",
            json={"outcome": "yes"},
        )

        self.assertEqual(response.status_code, 403)
        self.events.find_one.assert_not_called()

    def test_moderator_can_resolve_bet(self):
        moderator = next(role for role in self.roles if role["rank"] == "Moderator")
        self.actor["rank_id"] = moderator["_id"]
        with self.client.session_transaction() as session:
            session.pop("admin_user_id", None)
        event_id = ObjectId()
        now = datetime.now(timezone.utc)
        event = {
            "_id": event_id,
            "kind": "bet",
            "status": "closed",
            "question": "Will it happen?",
            "choices": [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "created_at": now,
            "expires_at": now,
            "votes": [],
            "stakes": [],
        }
        resolved = {
            **event,
            "status": "resolved",
            "settlement": {
                "outcome": "yes",
                "void": False,
                "state": "applied",
                "credits": [],
            },
        }
        self.events.find_one.return_value = event
        with (
            patch.object(routes, "expire_chat_events"),
            patch.object(routes, "settle_bet_event", return_value=(resolved, 200)),
        ):
            response = self.client.post(
                f"/admin/chat-events/{event_id}/resolve",
                json={"outcome": "yes"},
            )

        self.assertEqual(response.status_code, 200)

    def test_largest_remainder_is_exact_and_user_id_breaks_ties(self):
        first = ObjectId("000000000000000000000001")
        second = ObjectId("000000000000000000000002")
        stakes = [
            {"user_id": first, "choice_id": "yes", "amount": 1, "state": "placed"},
            {"user_id": second, "choice_id": "yes", "amount": 1, "state": "placed"},
            {"user_id": ObjectId(), "choice_id": "no", "amount": 1, "state": "placed"},
        ]

        credits, void = routes.allocate_bet_payouts(stakes, "yes")

        self.assertFalse(void)
        self.assertEqual(credits[first], 2)
        self.assertEqual(credits[second], 1)
        self.assertEqual(sum(credits[user] - 1 for user in (first, second)), 1)

    def test_no_winners_refunds_each_stake(self):
        first = ObjectId()
        second = ObjectId()
        stakes = [
            {"user_id": first, "choice_id": "no", "amount": 7, "state": "placed"},
            {"user_id": second, "choice_id": "no", "amount": 9, "state": "placed"},
        ]

        credits, void = routes.allocate_bet_payouts(stakes, "yes")

        self.assertTrue(void)
        self.assertEqual(credits, {first: 7, second: 9})


if __name__ == "__main__":
    unittest.main()
