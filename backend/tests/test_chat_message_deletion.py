import json
import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bson import ObjectId
from flask import Flask

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import testing_env  # noqa: F401  (must come before the backend imports)
from memory_db import MemoryCursor, isolate_routes_collections
import routes
from permission_fixtures import configure_role_permissions


class SocketEventRegistry:
    def __init__(self):
        self.handlers = {}
        self.emit = Mock()

    def on(self, event):
        def register(handler):
            self.handlers[event] = handler
            return handler

        return register


class ChatMessageDeletionTests(unittest.TestCase):
    def setUp(self):
        isolate_routes_collections(self, routes)
        self.app = Flask(__name__)
        self.app.secret_key = "test-only-secret"
        self.socketio = Mock()
        routes.registerroutes(self.app, self.socketio)
        self.client = self.app.test_client()
        self.users = Mock()
        self.ranks = Mock()
        self.permissions = Mock()
        self.chat = Mock()
        self.chat.count_documents.return_value = 0
        self.chat.find.return_value = MemoryCursor()  # history refill after a delete
        self.lastmessages = deque(maxlen=routes.MAX_MESSAGES)
        self.patches = [
            patch.object(routes, "colusers", self.users),
            patch.object(routes, "colranks", self.ranks),
            patch.object(routes, "colpermissions", self.permissions),
            patch.object(routes, "colchat", self.chat),
            patch.object(routes, "lastmessages", self.lastmessages),
        ]
        for active_patch in self.patches:
            active_patch.start()
        configure_role_permissions(routes, self.ranks, self.permissions)
        self.addCleanup(self._stop_patches)

    def _stop_patches(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()

    def _delete(self, actor_rank, owner_rank, *, system=False, same_owner=False, hide_deleted=False):
        actor = {
            "_id": ObjectId(),
            "username": "actor",
            "rank": actor_rank,
        }
        owner = {
            "_id": ObjectId(),
            "username": "actor" if same_owner else "owner",
            "rank": owner_rank,
        }
        message = {
            "_id": ObjectId(),
            "user": owner["username"],
            "message": "test message",
        }
        if system:
            message = {
                "_id": ObjectId(),
                "system": True,
                "message": "test activity",
            }
        if hide_deleted:
            message["deleted"] = True
        routes.lastmessages.clear()
        routes.lastmessages.append({"id": str(message["_id"]), "message": message["message"]})
        self.chat.find_one.return_value = message
        self.chat.update_one.return_value = SimpleNamespace(matched_count=1)
        self.users.find_one.side_effect = lambda query, *_args, **_kwargs: (
            actor if query.get("_id") == actor["_id"]
            else owner if query.get("username") == owner["username"]
            else None
        )
        events = SocketEventRegistry()
        routes.registersocketiohandlers(events)
        with (
            patch.object(routes, "socket_users", {
                "socket-id": {"user_id": str(actor["_id"]), "username": actor["username"]},
            }),
            patch.object(routes, "request", SimpleNamespace(sid="socket-id")),
        ):
            result = events.handlers["delete_message"]({
                "messageId": str(message["_id"]),
                **({"hideDeleted": True} if hide_deleted else {}),
            })
        return result, events, actor, owner, message

    def test_user_can_soft_delete_own_message_and_broadcast_deletion(self):
        result, events, _actor, _owner, message = self._delete(
            "User",
            "User",
            same_owner=True,
        )

        self.assertEqual(result, {"status": "ok"})
        deleted_message = next(
            cached
            for cached in routes.lastmessages
            if cached.get("id") == str(message["_id"])
        )
        self.assertEqual(
            deleted_message,
            {
                "id": str(message["_id"]),
                "system": True,
                "message": "message deleted",
                "deleted": True,
            },
        )
        with patch.object(routes, "add_current_ranks", side_effect=lambda messages: messages):
            history_response = self.client.get("/chathistory")
        self.assertEqual(
            json.loads(history_response.get_data(as_text=True)),
            [deleted_message],
        )
        self.chat.update_one.assert_called_once_with(
            {"_id": message["_id"], "deleted": {"$ne": True}},
            {"$set": {"deleted": True}},
        )
        self.chat.delete_one.assert_not_called()
        events.emit.assert_called_once_with(
            "chat_message_deleted",
            {"messageId": str(message["_id"]), "system": False},
        )

    def test_user_cannot_delete_another_users_message(self):
        result, events, _actor, _owner, _message = self._delete("User", "User")
        self.assertEqual(result["status"], "error")
        self.chat.update_one.assert_not_called()
        events.emit.assert_not_called()

    def test_out_of_scope_rank_cannot_delete_messages(self):
        result, _events, _actor, _owner, _message = self._delete(
            "Subscriber",
            "Subscriber",
            same_owner=True,
        )

        self.assertEqual(result["status"], "error")
        self.chat.update_one.assert_not_called()

    def test_moderator_can_delete_user_and_vip_messages(self):
        for owner_rank in ("User", "VIP"):
            with self.subTest(owner_rank=owner_rank):
                self.chat.reset_mock()
                result, _events, _actor, _owner, _message = self._delete(
                    "Moderator",
                    owner_rank,
                )
                self.assertEqual(result, {"status": "ok"})

    def test_moderator_cannot_delete_other_staff_or_system_messages(self):
        for owner_rank, system in (("Moderator", False), ("Admin", False), ("User", True)):
            with self.subTest(owner_rank=owner_rank, system=system):
                self.chat.reset_mock()
                result, _events, _actor, _owner, _message = self._delete(
                    "Mod",
                    owner_rank,
                    system=system,
                )
                self.assertEqual(result["status"], "error")
                self.chat.update_one.assert_not_called()

    def test_vip_moderator_has_moderator_chat_deletion_permissions(self):
        for owner_rank, system, same_owner, expected in (
            ("VIP Moderator", False, True, "ok"),
            ("User", False, False, "ok"),
            ("VIP", False, False, "ok"),
            ("Moderator", False, False, "error"),
            ("User", True, False, "error"),
        ):
            with self.subTest(owner_rank=owner_rank, system=system, same_owner=same_owner):
                result, _events, _actor, _owner, _message = self._delete(
                    "VIP Moderator", owner_rank, system=system, same_owner=same_owner,
                )
                self.assertEqual(result["status"], expected)

    def test_admin_can_remove_a_deleted_message_line_but_it_stays_stored(self):
        result, events, _actor, _owner, message = self._delete("Admin", "User", hide_deleted=True)

        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(list(routes.lastmessages), [])
        self.chat.update_one.assert_called_once_with(
            {"_id": message["_id"], "deleted": True, "hidden": {"$ne": True}},
            {"$set": {"hidden": True}},
        )
        self.chat.delete_one.assert_not_called()
        events.emit.assert_called_once_with(
            "chat_message_deleted",
            {"messageId": str(message["_id"]), "system": True},
        )
        self.assertIsNone(routes.serialize_chat_history_message({**message, "hidden": True}))

    def test_only_admin_can_remove_a_deleted_message_line(self):
        for rank, same_owner in (("User", True), ("Moderator", False), ("VIP Moderator", True)):
            with self.subTest(rank=rank):
                self.chat.reset_mock()
                result, events, _actor, _owner, _message = self._delete(
                    rank, "User", same_owner=same_owner, hide_deleted=True,
                )
                self.assertEqual(result["status"], "error")
                self.chat.update_one.assert_not_called()
                events.emit.assert_not_called()

    def test_admin_can_delete_system_messages(self):
        result, events, _actor, _owner, message = self._delete(
            "Admin",
            "Admin",
            system=True,
        )

        self.assertEqual(result, {"status": "ok"})
        events.emit.assert_called_once_with(
            "chat_message_deleted",
            {"messageId": str(message["_id"]), "system": True},
        )

    def test_regular_user_inspection_does_not_return_email(self):
        actor = {"_id": ObjectId(), "username": "viewer", "rank": "User"}
        target = {
            "_id": ObjectId(),
            "username": "target",
            "rank": "VIP",
            "points": 25,
            "email": "private@example.test",
        }
        self.users.find_one.side_effect = lambda query, *_args, **_kwargs: (
            actor if query.get("_id") == actor["_id"]
            else target if query.get("username") == target["username"]
            else None
        )
        with self.client.session_transaction() as session:
            session["user_id"] = str(actor["_id"])

        response = self.client.get("/admin/users/target")

        self.assertEqual(response.status_code, 200)
        profile = response.get_json()["user"]
        self.assertEqual(profile["rank"], "VIP")
        self.assertIsNone(profile["email"])
        self.assertEqual(profile["badges"], [])
        self.assertIsNone(profile["registered_at"])

    def test_chat_history_resolves_mentioned_users_rank_color(self):
        sender = {"username": "sender", "rank": "User"}
        mentioned_user = {"username": "Owner", "rank": "VIP"}
        self.users.find.return_value = [sender, mentioned_user]

        messages = routes.add_current_ranks([
            {"user": "sender", "message": "Hello @oWnEr"},
        ])

        self.assertEqual(
            messages[0]["mention_ranks"]["owner"],
            {"rank": "VIP", "rank_color": "#ffffff"},
        )


if __name__ == "__main__":
    unittest.main()
