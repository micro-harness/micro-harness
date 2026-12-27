# Copyright (c) 2026 TrixSec
# Licensed under the MIT License. See LICENSE file for details.
# File: harness/streaming/routes/providers.py - Provider catalog, OAuth, custom endpoints, and /models routes.

from __future__ import annotations

import asyncio
import json
from typing import Any


async def handle_provider_routes(
    server: Any,
    method: str,
    path: str,
    query: dict[str, list[str]],
    headers: dict[str, str],
    body: bytes,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> bool:
    if path != "/models" and not path.startswith("/providers"):
        return False

    if method == "GET" and path == "/providers/dashboard":
        from ...providers.catalog import get_provider, list_providers, provider_count

        q = query.get("q", [""])[0].strip().lower()
        featured_order = (
            "nvidia",
            "groq",
            "openai",
            "anthropic",
            "google",
            "openrouter",
            "deepseek",
            "xai",
            "mistral",
            "fireworks-ai",
            "togetherai",
            "cerebras",
            "cohere",
            "huggingface",
            "amazon-bedrock",
            "azure",
            "perplexity",
            "moonshotai",
            "minimax",
            "zai",
        )
        featured_rank = {pid: idx for idx, pid in enumerate(featured_order)}
        oauth_mgr = server._get_oauth_manager()
        oauth_ids = {p["id"] for p in oauth_mgr.list_providers()}
        cloud_items: list[dict[str, Any]] = []
        for pid in list_providers():
            if pid in oauth_ids:
                continue
            prof = get_provider(pid)
            if prof is None:
                continue
            if q and q not in pid.lower() and q not in prof.name.lower() and not any(q in e.lower() for e in prof.env):
                continue
            key_val = prof.resolve_api_key()
            has_key = bool(key_val)
            masked = f"{key_val[:4]}…{key_val[-4:]}" if key_val and len(key_val) > 10 else ("••••••" if key_val else "")
            cloud_items.append(
                {
                    "id": prof.id,
                    "name": prof.name,
                    "base_url": prof.base_url,
                    "env": list(prof.env),
                    "transport": prof.transport,
                    "configured": has_key,
                    "masked_key": masked,
                    "model_count": len(prof.models),
                    "featured": pid in featured_rank,
                }
            )
        cloud_items.sort(
            key=lambda item: (
                0 if item["configured"] else 1,
                0 if item["featured"] else 1,
                featured_rank.get(item["id"], 999),
                item["name"].lower(),
            )
        )
        custom_store = server._get_custom_store()
        await server._send_json(
            writer,
            "200 OK",
            {
                "env_path": str(server._resolve_env_path()),
                "total_catalog": provider_count(),
                "oauth": oauth_mgr.list_providers(),
                "cloud": cloud_items,
                "custom": custom_store.list(),
            },
        )
        return True

    if method == "POST" and path == "/providers/apply":
        from ...providers.oauth import upsert_dotenv_values

        payload = json.loads(body.decode("utf-8")) if body else {}
        raw_updates = payload.get("env_updates") or {}
        if not isinstance(raw_updates, dict):
            await server._send_json(writer, "400 Bad Request", {"error": "env_updates must be an object"})
            return True
        updates = {str(k).strip(): str(v).strip() for k, v in raw_updates.items() if str(k).strip()}
        env_path = server._resolve_env_path()
        applied = upsert_dotenv_values(env_path, updates)
        server._live_models_cache.clear()
        await server._send_json(
            writer,
            "200 OK",
            {"ok": True, "applied_keys": applied, "env_path": str(env_path)},
        )
        return True

    if method == "POST" and path.startswith("/providers/oauth/") and path.endswith("/connect"):
        pid = path[len("/providers/oauth/") : -len("/connect")].strip("/")
        payload = json.loads(body.decode("utf-8")) if body else {}
        mode = str(payload.get("mode") or "").strip() or None
        token = str(payload.get("token") or "").strip() or None
        base_url = str(payload.get("base_url") or "").strip() or None
        try:
            state = await server._get_oauth_manager().start_login(
                pid,
                mode=mode,
                token=token,
                base_url=base_url,
            )
        except KeyError as exc:
            await server._send_json(writer, "404 Not Found", {"error": str(exc)})
            return True
        server._live_models_cache.clear()
        await server._send_json(writer, "200 OK", {"ok": True, "provider": state})
        return True

    if method == "POST" and path.startswith("/providers/oauth/") and path.endswith("/refresh"):
        pid = path[len("/providers/oauth/") : -len("/refresh")].strip("/")
        try:
            state = await server._get_oauth_manager().refresh(pid)
        except KeyError as exc:
            await server._send_json(writer, "404 Not Found", {"error": str(exc)})
            return True
        except ValueError as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        server._live_models_cache.clear()
        await server._send_json(writer, "200 OK", {"ok": True, "provider": state})
        return True

    if method == "GET" and path.startswith("/providers/oauth/") and path.endswith("/status"):
        pid = path[len("/providers/oauth/") : -len("/status")].strip("/")
        state = server._get_oauth_manager().get_state(pid)
        if state is None:
            await server._send_json(writer, "404 Not Found", {"error": f"Unknown OAuth provider: {pid}"})
            return True
        await server._send_json(writer, "200 OK", {"ok": True, "provider": state})
        return True

    if method == "POST" and path.startswith("/providers/oauth/") and path.endswith("/disconnect"):
        pid = path[len("/providers/oauth/") : -len("/disconnect")].strip("/")
        try:
            state = await server._get_oauth_manager().disconnect(pid)
        except KeyError as exc:
            await server._send_json(writer, "404 Not Found", {"error": str(exc)})
            return True
        server._live_models_cache.clear()
        await server._send_json(writer, "200 OK", {"ok": True, "provider": state})
        return True

    if method == "POST" and path == "/providers/custom":
        from ...providers.base import ModelSpec, ProviderProfile
        from ...providers.catalog import register_provider

        payload = json.loads(body.decode("utf-8")) if body else {}
        try:
            rec = server._get_custom_store().upsert(
                provider_id=str(payload.get("id") or ""),
                name=str(payload.get("name") or ""),
                base_url=str(payload.get("base_url") or ""),
                api_key=str(payload.get("api_key") or ""),
                models=payload.get("models") if isinstance(payload.get("models"), list) else [],
            )
        except ValueError as exc:
            await server._send_json(writer, "400 Bad Request", {"error": str(exc)})
            return True
        if payload.get("api_key") and rec.get("env"):
            from ...providers.oauth import upsert_dotenv_values

            upsert_dotenv_values(server._resolve_env_path(), {rec["env"][0]: str(payload["api_key"]).strip()})
        register_provider(
            ProviderProfile(
                id=rec["id"],
                name=rec["name"],
                base_url=rec["base_url"],
                env=tuple(rec["env"]),
                transport="openai_compat",
                models={m: ModelSpec(id=m, context_window=128_000, max_tokens=8_192) for m in rec.get("models") or ()},
            )
        )
        server._live_models_cache.clear()
        await server._send_json(writer, "200 OK", {"ok": True, "provider": rec})
        return True

    if method == "POST" and path == "/providers/custom/delete":
        from ...providers.catalog import _PROFILE_CACHE

        payload = json.loads(body.decode("utf-8")) if body else {}
        pid = str(payload.get("id") or "").strip()
        ok = server._get_custom_store().delete(pid)
        _PROFILE_CACHE.pop(pid, None)
        server._live_models_cache.clear()
        await server._send_json(writer, "200 OK", {"ok": ok, "id": pid})
        return True

    if method == "GET" and path == "/providers":
        from ...providers.catalog import get_provider, list_providers, provider_count

        q = query.get("q", [""])[0].lower()
        all_ids = list_providers()
        ids = [p for p in all_ids if not q or q in p.lower()]
        configured = [p for p in ids if (prof := get_provider(p)) is not None and bool(prof.resolve_api_key())]
        cfg_set = set(configured)
        ordered = sorted(ids, key=lambda p: (0 if p in cfg_set else 1, p))
        await server._send_json(
            writer,
            "200 OK",
            {
                "total": provider_count(),
                "filtered": len(ordered),
                "providers": ordered,
                "configured": configured,
            },
        )
        return True

    if method == "GET" and path == "/models":
        from ...providers.catalog import get_provider, list_providers, resolve_context_window

        q = query.get("q", [""])[0].lower()
        refresh = query.get("refresh", ["0"])[0] == "1"
        active_spec = str(server.default_agent.model) if server.default_agent is not None else ""
        models_out: list[dict[str, Any]] = []
        seen_specs: set[str] = set()
        configured_provs = []
        for pid in list_providers():
            prof = get_provider(pid)
            if prof is not None and prof.resolve_api_key():
                configured_provs.append(prof)

        live_lists = await asyncio.gather(
            *(asyncio.to_thread(server._fetch_live_models, prof, refresh) for prof in configured_provs),
            return_exceptions=True,
        )
        for prof, live in zip(configured_provs, live_lists):
            if prof.transport == "openai_codex_responses" and isinstance(live, list) and live:
                mids = list(live)
            else:
                mids = list(prof.models.keys())
                seen_mids = set(mids)
                if isinstance(live, list):
                    for mid in live:
                        if mid not in seen_mids:
                            seen_mids.add(mid)
                            mids.append(mid)
            for mid in mids:
                full_spec = f"{prof.id}:{mid}"
                if full_spec in seen_specs:
                    continue
                seen_specs.add(full_spec)
                if q and q not in full_spec.lower() and q not in prof.name.lower():
                    continue
                models_out.append(
                    {
                        "provider": prof.id,
                        "provider_name": prof.name,
                        "model_id": mid,
                        "model": full_spec,
                        "context_window": resolve_context_window(prof.id, mid),
                        "active": full_spec == active_spec,
                    }
                )
        if active_spec and active_spec not in seen_specs and ":" in active_spec:
            apid, amid = active_spec.split(":", 1)
            if not q or q in active_spec.lower():
                aprof = get_provider(apid)
                models_out.insert(
                    0,
                    {
                        "provider": apid,
                        "provider_name": aprof.name if aprof else apid,
                        "model_id": amid,
                        "model": active_spec,
                        "context_window": resolve_context_window(apid, amid),
                        "active": True,
                    },
                )
        await server._send_json(
            writer,
            "200 OK",
            {"total": len(models_out), "models": models_out, "active": active_spec},
        )
        return True

    if method == "GET" and path.startswith("/providers/"):
        from ...providers.catalog import get_provider

        pid = path[len("/providers/") :]
        prof = get_provider(pid)
        if prof is None:
            await server._send_json(writer, "404 Not Found", {"error": f"Unknown provider: {pid}"})
            return True
        has_key = bool(prof.resolve_api_key())
        refresh = query.get("refresh", ["0"])[0] == "1"
        merged_models: list[str] = list(prof.models.keys())
        seen_m = set(merged_models)
        if has_key:
            live = await asyncio.to_thread(server._fetch_live_models, prof, refresh)
            for mid in live:
                if mid not in seen_m:
                    seen_m.add(mid)
                    merged_models.append(mid)
        active_spec = str(server.default_agent.model) if server.default_agent is not None else ""
        if active_spec.startswith(f"{prof.id}:"):
            amid = active_spec.split(":", 1)[1]
            if amid not in seen_m:
                merged_models.insert(0, amid)
        await server._send_json(
            writer,
            "200 OK",
            {
                "id": prof.id,
                "name": prof.name,
                "base_url": prof.base_url,
                "env": list(prof.env),
                "transport": prof.transport,
                "has_api_key": has_key,
                "total_models": len(merged_models),
                "models": merged_models,
            },
        )
        return True

    return False
