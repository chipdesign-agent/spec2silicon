from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.api.v3.collaboration import register_collaboration
from app.design.collaboration import Command, Collaboration, checkout_header, owns, permissions, transition
from app.errors import AccessDeniedError, ConflictError
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role

scope = ResourceScope.workspace_scope("local", "project", "work", "user:owner")


def rights(role):
    return permissions(Principal(subject="user:member", kind=PrincipalKind.USER,
                                 bindings=(RoleBinding(scope=scope, role=role),)), scope)


def test_review_roles():
    assert rights(Role.AUDITOR) == dict(edit=False, review=True, decide=True, force=False)
    assert not any(rights(Role.VIEWER).values())
    assert rights(Role.DEVELOPER)["edit"] and not rights(Role.DEVELOPER)["decide"]
    with pytest.raises(ValidationError):
        RoleBinding(scope=ResourceScope.tenant_scope("local"), role=Role.AUDITOR)


def test_checkout_expires_and_is_bound_to_actor_and_session():
    row = dict(holder="user:alice", lease_id="first", remaining=1)
    token = checkout_header.set("first")
    try:
        assert owns(row, "user:alice")
        assert not owns(row, "user:bob")
        assert not owns(dict(row, remaining=0), "user:alice")
        assert not owns(dict(row, lease_id="next"), "user:alice")
    finally:
        checkout_header.reset(token)


def test_stale_force_release():
    with pytest.raises(ConflictError):
        Collaboration(None, None).checkout(None, (), "user:owner", Command(op="force", version=1, text="abandoned"),
                                           {"holder": "user:b", "fence": 2}, {"force": True})


def test_review_requires_independent_decision():
    doc = {"state":"open", "anchor":{"run_id":"a"}}
    dev, auditor = rights(Role.DEVELOPER), rights(Role.AUDITOR)
    with pytest.raises(ConflictError):
        transition(doc, Command(op="approve"), "user:b", auditor, None)
    transition(doc, Command(op="start"), "user:a", dev, None)
    with pytest.raises(AccessDeniedError):
        transition(doc, Command(op="submit"), "user:b", auditor, None)
    transition(doc, Command(op="submit"), "user:a", dev, {"run_id":"b","requested_by":"user:a"})
    for subject, role in [("user:a", auditor), ("user:b", dev)]:
        with pytest.raises(AccessDeniedError):
            transition(doc, Command(op="approve"), subject, role, None)
    transition(doc, Command(op="approve"), "user:b", auditor, None)
    assert (doc["state"],doc["gate"]) == ("closed","approved")


def test_wrong_design_rejected():
    from app.errors import ResourceNotFoundError
    manager = SimpleNamespace(get_run=lambda **_: SimpleNamespace(design_id="other"))
    with pytest.raises(ResourceNotFoundError):
        Collaboration(None, manager).evidence(scope, "id", Command(op="open",run_id="0"*32))


def test_collaboration_routes():
    app = FastAPI()
    register_collaboration(app)
    assert set(next(iter(app.openapi()["paths"].values()))) == {"get","post"}
