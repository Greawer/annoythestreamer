from bson import ObjectId


def configure_role_permissions(routes, ranks, permissions):
    roles = [
        {"_id": ObjectId(), "rank": name, "color": "#ffffff"}
        for name in ("Admin", "Moderator", "Mod", "VIP", "User", "Subscriber")
    ]
    permissions_by_id = {}
    ranks.find.return_value = roles

    def find_role(query, *_args, **_kwargs):
        requested_id = query.get("_id")
        if requested_id is not None:
            return next(
                (role for role in roles if role["_id"] == requested_id),
                None,
            )
        requested = query.get("rank")
        if isinstance(requested, str):
            return next(
                (role for role in roles if role["rank"].casefold() == requested.casefold()),
                None,
            )
        return None

    def update_role(query, update, upsert=False, **_kwargs):
        requested_id = query.get("_id")
        requested_rank = query.get("rank")
        role = next(
            (
                item for item in roles
                if requested_id is not None and item["_id"] == requested_id
                or isinstance(requested_rank, str)
                and item["rank"].casefold() == requested_rank.casefold()
            ),
            None,
        )
        if role:
            role.update(update.get("$set", {}))
        elif upsert:
            role = dict(update.get("$setOnInsert", {}))
            role["_id"] = ObjectId()
            roles.append(role)

    def find_permissions(query, *_args, **_kwargs):
        return permissions_by_id.get(query.get("rank_id"))

    def update_permissions(query, update, upsert=False, **_kwargs):
        rank_id = query.get("rank_id")
        profile = permissions_by_id.get(rank_id)
        if profile is not None:
            for field, expected in query.items():
                if field.startswith("capabilities.") and isinstance(expected, dict) and "$exists" in expected:
                    capability = field.split(".", 1)[1]
                    exists = capability in profile.get("capabilities", {})
                    if exists != expected["$exists"]:
                        return
            for field, value in update.get("$set", {}).items():
                target = profile
                parts = field.split(".")
                for part in parts[:-1]:
                    target = target.setdefault(part, {})
                target[parts[-1]] = value
            for field, value in update.get("$addToSet", {}).items():
                target = profile
                parts = field.split(".")
                for part in parts[:-1]:
                    target = target[part]
                for item in value["$each"]:
                    if item not in target[parts[-1]]:
                        target[parts[-1]].append(item)
        elif upsert:
            permissions_by_id[rank_id] = update["$setOnInsert"]

    ranks.find_one.side_effect = find_role
    ranks.update_one.side_effect = update_role
    permissions.find_one.side_effect = find_permissions
    permissions.update_one.side_effect = update_permissions
    routes.seed_role_permissions()
    return roles, permissions_by_id
