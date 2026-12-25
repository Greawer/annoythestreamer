import copy
import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask
from pymongo.errors import DuplicateKeyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
import routes
from permission_fixtures import configure_role_permissions


class ButtonUsers:
    def __init__(self, documents):
        self.documents = [copy.deepcopy(document) for document in documents]

    @staticmethod
    def matches(document, query):
        for field, expected in query.items():
            if field.startswith("$"):
                continue
            actual = document.get(field)
            if isinstance(expected, dict):
                if "$exists" in expected and (field in document) != expected["$exists"]:
                    return False
            elif actual != expected:
                return False
        return True

    def find_one(self, query, *_args, **_kwargs):
        user = next((item for item in self.documents if self.matches(item, query)), None)
        return copy.deepcopy(user) if user else None

    def find_one_and_update(self, query, update, **_kwargs):
        user = next((item for item in self.documents if item["_id"] == query.get("_id")), None)
        if not user:
            return None
        if not self.matches(user, {key: value for key, value in query.items() if not key.startswith("$")}):
            return None
        if "$expr" in query and user.get("pending_point_operation") is not None:
            return None
        if "$expr" in query:
            price = query["$expr"]["$gte"][1]
            if user.get("points", 0) < price:
                return None
        if "$inc" in update:
            user["points"] = user.get("points", 0) + update["$inc"].get("points", 0)
        user.update(copy.deepcopy(update["$set"]))
        for field in update.get("$unset", {}):
            user.pop(field, None)
        return copy.deepcopy(user)

    def update_one(self, query, update, **_kwargs):
        user = next((item for item in self.documents if item["_id"] == query.get("_id")), None)
        if not user or user.get("pending_point_operation") != query.get("pending_point_operation"):
            return SimpleNamespace(matched_count=0, modified_count=0)
        for field in update.get("$unset", {}):
            user.pop(field, None)
        return SimpleNamespace(matched_count=1, modified_count=1)


class ButtonActions:
    def __init__(self):
        self.documents = []

    def find_one(self, query):
        action = next(
            (item for item in self.documents if all(item.get(key) == value for key, value in query.items())),
            None,
        )
        return copy.deepcopy(action) if action else None

    def insert_one(self, document):
        if self.find_one({
            "user_id": document["user_id"],
            "request_id": document["request_id"],
        }):
            raise DuplicateKeyError("duplicate Button request")
        document.setdefault("_id", ObjectId())
        self.documents.append(copy.deepcopy(document))

    def update_one(self, query, update, **_kwargs):
        action = next(
            (item for item in self.documents if all(item.get(key) == value for key, value in query.items())),
            None,
        )
        if not action:
            return SimpleNamespace(matched_count=0, modified_count=0)
        action.update(copy.deepcopy(update.get("$set", {})))
        return SimpleNamespace(matched_count=1, modified_count=1)


class ButtonChat:
    def __init__(self):
        self.documents = []

    def insert_one(self, document):
        activity_id = document.get("activity_id")
        if activity_id and any(item.get("activity_id") == activity_id for item in self.documents):
            raise DuplicateKeyError("duplicate chat activity")
        self.documents.append(copy.deepcopy(document))

    def find_one(self, query):
        return next(
            (copy.deepcopy(item) for item in self.documents if all(
                item.get(key) == value for key, value in query.items()
            )),
            None,
        )

    def count_documents(self, query):
        return sum(
            all(item.get(key) == value for key, value in query.items())
            for item in self.documents
        )


class ButtonTransactions:
    def __init__(self):
        self.documents = {}
        self.fail_next = False

    def update_one(self, query, update, upsert=False):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("simulated point ledger failure")
        key = (query["user_id"], query["request_id"])
        self.documents.setdefault(key, copy.deepcopy(update["$setOnInsert"]))
        return SimpleNamespace(matched_count=1, modified_count=0, upserted_id=None)


class ButtonRewardTests(unittest.TestCase):
    def setUp(self):
        self.user = {
            "_id": ObjectId(),
            "username": "button-user",
            "rank": "User",
            "points": 1_000_000,
        }
        self.admin = {
            "_id": ObjectId(),
            "username": "button-admin",
            "rank": "Admin",
            "points": 1_000_000,
        }
        self.moderator = {
            "_id": ObjectId(),
            "username": "button-moderator",
            "rank": "Moderator",
            "points": 1_000_000,
        }
        self.users = ButtonUsers([self.user, self.admin, self.moderator])
        self.actions = ButtonActions()
        self.chat = ButtonChat()
        self.transactions = ButtonTransactions()
        self.ranks = Mock()
        self.permissions = Mock()
        self.socketio = Mock()
        self.pricing = copy.deepcopy(routes.DEFAULT_POINT_PRICING)
        self.patches = [
            patch.object(routes, "colusers", self.users),
            patch.object(routes, "colbuttonactions", self.actions),
            patch.object(routes, "colchat", self.chat),
            patch.object(routes, "colpointtransactions", self.transactions),
            patch.object(routes, "colranks", self.ranks),
            patch.object(routes, "colpermissions", self.permissions),
            patch.object(routes, "load_point_pricing", side_effect=lambda: copy.deepcopy(self.pricing)),
            patch.object(routes, "lastmessages", deque(maxlen=routes.MAX_MESSAGES)),
        ]
        for active_patch in self.patches:
            active_patch.start()
        self.roles, self.permissions_by_id = configure_role_permissions(
            routes,
            self.ranks,
            self.permissions,
        )
        self.app = Flask(__name__)
        self.app.secret_key = "test-only-secret"
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.addCleanup(self.stop_patches)

    def stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def role(self, name):
        return next(item for item in self.roles if item["rank"] == name)

    def user_document(self, source):
        return self.users.find_one({"_id": source["_id"]})

    def test_button_rank_lookup_projects_staff_metadata(self):
        self.ranks.find.side_effect = lambda _query, projection: [
            {
                "_id": role["_id"],
                **{field: role[field] for field in projection if field in role},
            }
            for role in self.roles
        ]

        result, status = routes.press_point_shop_button(
            self.user,
            "c9cf03ab-6341-41e2-a8d2-4576702d62cf",
            self.socketio,
        )

        self.assertEqual(status, 200)
        self.assertEqual(result["rank"], "Streamerling")

    def test_user_press_debits_once_assigns_streamerling_and_records_rainbow_activity(self):
        request_id = "4c835efb-b0c4-4d58-9418-61795d919a7b"
        first, first_status = routes.press_point_shop_button(self.user, request_id, self.socketio)
        second, second_status = routes.press_point_shop_button(self.user, request_id, self.socketio)
        updated_user = self.user_document(self.user)
        activities = {item["message"]: item for item in self.chat.documents}

        self.assertEqual((first_status, second_status), (200, 200))
        self.assertEqual(first["rank"], "Streamerling")
        self.assertEqual(first["usage_costs"]["normalmeme"], 3)
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(updated_user["points"], 0)
        self.assertEqual(updated_user["rank_id"], self.role("Streamerling")["_id"])
        self.assertNotIn("pending_point_operation", updated_user)
        self.assertEqual(len(self.transactions.documents), 1)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction["amount"], -1_000_000)
        self.assertEqual(
            activities["button-user JUST PRESSED THE BUTTON!!!"]["rainbow"],
            True,
        )
        self.assertEqual(len(self.chat.documents), 2)
        press_audio_events = [
            call for call in self.socketio.emit.call_args_list
            if call.args and call.args[0] == "button_press_audio"
        ]
        reward_audio_events = [
            call for call in self.socketio.emit.call_args_list
            if call.args and call.args[0] == "button_reward_audio"
        ]
        self.assertEqual(len(press_audio_events), 1)
        self.assertEqual(len(reward_audio_events), 1)
        self.assertEqual(
            press_audio_events[0].args[1],
            {"action_id": str(self.actions.documents[0]["_id"])},
        )
        self.assertLess(
            self.socketio.emit.call_args_list.index(press_audio_events[0]),
            self.socketio.emit.call_args_list.index(reward_audio_events[0]),
        )

    def test_ledger_failure_can_be_retried_without_charging_twice(self):
        request_id = "96d8d0d5-3a4d-45a0-853e-2d758a50f4f3"
        self.transactions.fail_next = True

        pending, pending_status = routes.press_point_shop_button(
            self.user,
            request_id,
            self.socketio,
        )
        self.assertEqual(
            sum(
                call.args and call.args[0] == "button_press_audio"
                for call in self.socketio.emit.call_args_list
            ),
            1,
        )
        self.assertEqual(
            sum(
                call.args and call.args[0] == "button_reward_audio"
                for call in self.socketio.emit.call_args_list
            ),
            0,
        )
        completed, completed_status = routes.press_point_shop_button(
            self.user,
            request_id,
            self.socketio,
        )

        self.assertEqual(pending_status, 503)
        self.assertEqual(pending["code"], "button_press_pending")
        self.assertEqual(completed_status, 200)
        self.assertTrue(completed["duplicate"] is False)
        self.assertEqual(self.user_document(self.user)["points"], 0)
        self.assertNotIn("pending_point_operation", self.user_document(self.user))
        self.assertEqual(len(self.transactions.documents), 1)
        self.assertEqual(len(self.chat.documents), 2)
        self.assertEqual(
            sum(
                call.args and call.args[0] == "button_press_audio"
                for call in self.socketio.emit.call_args_list
            ),
            1,
        )
        self.assertEqual(
            sum(
                call.args and call.args[0] == "button_reward_audio"
                for call in self.socketio.emit.call_args_list
            ),
            1,
        )

    def test_vip_receives_no_button_discount(self):
        vip = self.user_document(self.user)
        vip["rank"] = "VIP"
        self.users.documents[0] = vip

        result, status = routes.press_point_shop_button(
            vip,
            "1c6033a5-0094-478a-95af-94790e72e607",
            self.socketio,
        )

        self.assertEqual(status, 200)
        self.assertEqual(result["points"], 0)
        transaction = next(iter(self.transactions.documents.values()))
        self.assertEqual(transaction["amount"], -1_000_000)

    def test_moderator_receives_special_moderator_profile(self):
        result, status = routes.press_point_shop_button(
            self.moderator,
            "87642c1a-5eae-49ef-9325-02cb3c4a4fd8",
            self.socketio,
        )
        updated_user = self.user_document(self.moderator)
        profile = routes.role_permissions(updated_user)

        self.assertEqual(status, 200)
        self.assertEqual(result["rank"], "Streamerling Moderator")
        self.assertTrue(profile["staff"])
        self.assertTrue(profile["capabilities"]["manage_timeouts"])
        self.assertEqual(profile["capabilities"]["discount_percent"], 50)
        self.assertFalse(profile["capabilities"]["admin_console"])
        self.assertEqual(result["usage_costs"]["normalmeme"], 3)

    def test_vip_moderator_can_receive_special_moderator_rank(self):
        vip_moderator = self.user_document(self.moderator)
        vip_moderator["rank"] = "VIP Moderator"
        vip_moderator.pop("rank_id", None)
        self.users.documents = [
            vip_moderator if user["_id"] == vip_moderator["_id"] else user
            for user in self.users.documents
        ]
        result, status = routes.press_point_shop_button(
            vip_moderator,
            "a80b2b3c-91b5-4eab-bb7c-c0e52ddf8a78",
            self.socketio,
        )
        self.assertEqual(status, 200)
        self.assertEqual(result["rank"], "Streamerling Moderator")

    def test_admin_presses_and_keeps_the_rank(self):
        result, status = routes.press_point_shop_button(
            self.admin,
            "b18e27b5-31cb-483f-ae74-04a6c58e61cf",
            self.socketio,
        )
        self.assertEqual((status, result["rank"], result["points"]), (200, "Admin", 0))
        self.assertEqual(routes.get_user_role(self.user_document(self.admin))["rank"], "Admin")
        self.assertEqual(
            [item["message"] for item in self.chat.documents],
            [f"{self.admin['username']} JUST PRESSED THE BUTTON!!!"],
        )
        events = [call.args[0] for call in self.socketio.emit.call_args_list if call.args]
        self.assertNotIn("rank_changed", events)
        self.assertIn("button_press_audio", events)
        self.assertIn("button_reward_audio", events)
        self.assertEqual(len(self.transactions.documents), 1)

    def test_existing_special_rank_is_rejected_without_charge(self):
        special_user = {
            "_id": ObjectId(),
            "username": "special-user",
            "rank_id": self.role("Streamerling")["_id"],
            "points": 1_000_000,
        }
        self.users.documents.append(special_user)
        special_result, special_status = routes.press_point_shop_button(
            special_user,
            "4990ce87-b59f-403f-96d2-8a7cd66ec362",
            self.socketio,
        )

        self.assertEqual(special_status, 409)
        self.assertEqual(special_result["code"], "special_rank_already_assigned")
        self.assertEqual(special_user["points"], 1_000_000)
        self.assertEqual(self.transactions.documents, {})

    def test_insufficient_points_do_not_assign_rank_or_write_ledger(self):
        self.users.documents[0]["points"] = 999_999
        result, status = routes.press_point_shop_button(
            self.user,
            "4ae34116-769b-4b2c-ae95-e9a486329805",
            self.socketio,
        )

        self.assertEqual(status, 402)
        self.assertEqual(result["code"], "insufficient_points")
        self.assertEqual(self.user_document(self.user)["points"], 999_999)
        self.assertEqual(self.user_document(self.user)["rank"], "User")
        self.assertEqual(self.transactions.documents, {})

    def test_rank_change_before_atomic_update_prevents_charge(self):
        original_update = self.users.find_one_and_update
        vip_role = self.role("VIP")

        def change_rank_then_fail(query, update, **kwargs):
            self.users.documents[0]["rank_id"] = vip_role["_id"]
            self.users.documents[0].pop("rank", None)
            return None

        self.users.find_one_and_update = change_rank_then_fail
        result, status = routes.press_point_shop_button(
            self.user,
            "f6cf1342-4c79-493a-aa62-845a923f538e",
            self.socketio,
        )
        self.users.find_one_and_update = original_update

        self.assertEqual(status, 409)
        self.assertEqual(result["code"], "rank_changed")
        self.assertEqual(self.user_document(self.user)["points"], 1_000_000)
        self.assertEqual(self.transactions.documents, {})

    def test_only_admin_with_stored_capability_can_assign_special_rank_manually(self):
        target = {
            "_id": ObjectId(),
            "username": "rank-target",
            "rank": "User",
            "points": 0,
        }
        self.users.documents.append(target)
        with self.client.session_transaction() as session:
            session["user_id"] = str(self.moderator["_id"])
        denied = self.client.post(
            "/admin/users/rank-target/rank",
            json={"rank": "Streamerling"},
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.user_document(target)["rank"], "User")

        admin_role = self.role("Admin")
        admin_permissions = self.permissions_by_id[admin_role["_id"]]
        admin_permissions["capabilities"]["assign_special_rank"] = False
        with self.client.session_transaction() as session:
            session["user_id"] = str(self.admin["_id"])
        denied_without_capability = self.client.post(
            "/admin/users/rank-target/rank",
            json={"rank": "Streamerling"},
        )
        self.assertEqual(denied_without_capability.status_code, 403)

        admin_permissions["capabilities"]["assign_special_rank"] = True
        allowed = self.client.post(
            "/admin/users/rank-target/rank",
            json={"rank": "Streamerling"},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.get_json()["user"]["rank"], "Streamerling")

    def test_existing_admin_profile_receives_all_non_admin_staff_rank_ids(self):
        admin_role = self.role("Admin")
        moderator_roles = [
            role["_id"]
            for role in self.roles
            if role.get("staff") is True
            and role["rank"] != "Admin"
        ]
        streamerling_moderator_id = self.role("Streamerling Moderator")["_id"]
        admin_capabilities = self.permissions_by_id[admin_role["_id"]]["capabilities"]
        admin_capabilities["edit_staff_role_ids"] = [
            role_id for role_id in moderator_roles if role_id != streamerling_moderator_id
        ]

        routes.seed_role_permissions()

        updated_role_ids = admin_capabilities["edit_staff_role_ids"]
        self.assertCountEqual(updated_role_ids, moderator_roles)
        self.assertNotIn(admin_role["_id"], updated_role_ids)

    def test_admin_can_change_users_from_each_non_admin_special_rank(self):
        targets = []
        for rank_name in ("Streamerling", "Streamerling Moderator"):
            target = {
                "_id": ObjectId(),
                "username": f"rank-target-{rank_name.casefold().replace(' ', '-')}",
                "rank": rank_name,
                "rank_id": self.role(rank_name)["_id"],
                "points": 0,
            }
            self.users.documents.append(target)
            targets.append(target)

        with self.client.session_transaction() as session:
            session["user_id"] = str(self.admin["_id"])

        for target in targets:
            response = self.client.post(
                f"/admin/users/{target['username']}/rank",
                json={"rank": "User"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["user"]["rank"], "User")

    def test_admin_cannot_change_or_assign_the_immutable_admin_rank(self):
        admin_role = self.role("Admin")
        protected_target = {
            "_id": ObjectId(),
            "username": "protected-admin",
            "rank": "Admin",
            "rank_id": admin_role["_id"],
            "points": 0,
        }
        ordinary_target = {
            "_id": ObjectId(),
            "username": "ordinary-target",
            "rank": "User",
            "rank_id": self.role("User")["_id"],
            "points": 0,
        }
        self.users.documents.extend((protected_target, ordinary_target))
        with self.client.session_transaction() as session:
            session["user_id"] = str(self.admin["_id"])

        change_protected = self.client.post(
            "/admin/users/protected-admin/rank",
            json={"rank": "User"},
        )
        assign_admin = self.client.post(
            "/admin/users/ordinary-target/rank",
            json={"rank": "Admin"},
        )

        self.assertNotEqual(change_protected.status_code, 200)
        self.assertNotEqual(assign_admin.status_code, 200)
        self.assertEqual(self.user_document(protected_target)["rank"], "Admin")
        self.assertEqual(self.user_document(ordinary_target)["rank"], "User")

    def test_shop_catalog_exposes_configured_button_price(self):
        self.pricing["catalog"]["button"]["press"] = 4_321
        with patch.object(
            routes,
            "list_shop_assets",
            return_value={
                "emoji": [],
                "sound": [],
                "theme": [],
                "running_meme": [],
            },
        ):
            with self.client.session_transaction() as session:
                session["user_id"] = str(self.user["_id"])
            response = self.client.get("/shop/catalog")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["button_price"], 4_321)

    def test_press_endpoint_uses_session_identity_not_client_rank_or_username(self):
        request_id = "d25d4d74-b180-4de0-972d-dd94559540c8"
        with self.client.session_transaction() as session:
            session["user_id"] = str(self.user["_id"])

        response = self.client.post(
            "/shop/button/press",
            json={
                "request_id": request_id,
                "username": "button-admin",
                "rank": "Admin",
                "points": 0,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["rank"], "Streamerling")
        self.assertEqual(response.get_json()["points"], 0)
        self.assertEqual(self.user_document(self.user)["rank_id"], self.role("Streamerling")["_id"])

    def test_rank_colors_and_special_permission_defaults_are_seeded(self):
        self.assertEqual(self.role("User")["color"], "#2c46d5")
        self.assertEqual(self.role("Streamerling")["color"], "#ffffff")
        self.assertEqual(self.role("Streamerling Moderator")["color"], "#86cecb")
        self.assertFalse(self.role("Streamerling")["staff"])
        self.assertTrue(self.role("Streamerling Moderator")["staff"])
        self.assertEqual(
            self.permissions_by_id[self.role("Streamerling")["_id"]]
            ["capabilities"]["discount_percent"],
            50,
        )
        self.assertEqual(
            self.permissions_by_id[self.role("Streamerling Moderator")["_id"]]
            ["capabilities"]["discount_percent"],
            50,
        )


if __name__ == "__main__":
    unittest.main()
