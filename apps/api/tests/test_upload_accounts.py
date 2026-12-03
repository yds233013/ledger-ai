"""Choosing which account an upload belongs to, and spending per account.

An Amex statement used to land in whatever account came first. The uploader
now picks one of their accounts or names a new one.
"""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledgerai.models import Account, Upload

CSV = b"Date,Description,Amount\n2026-11-03,STARBUCKS STORE 05813,-6.45\n"


def _post(client: AsyncClient, headers: dict, data: dict, body: bytes = CSV):
    return client.post(
        "/api/uploads", headers=headers, files={"file": ("amex.csv", body, "text/csv")}, data=data
    )


async def test_a_new_account_is_created_and_recorded_on_the_upload(
    client: AsyncClient, auth_headers: dict, sync_db: Session, demo_data: dict
) -> None:
    response = await _post(
        client, auth_headers, {"new_account_name": "Amex Gold", "new_account_type": "credit"}
    )
    assert response.status_code == 201, response.text
    assert response.json()["account_name"] == "Amex Gold"

    sync_db.expire_all()
    account = sync_db.execute(
        select(Account).where(Account.user_id == demo_data["user"].id, Account.name == "Amex Gold")
    ).scalar_one()
    assert account.account_type == "credit"
    upload = sync_db.get(Upload, uuid.UUID(response.json()["id"]))
    assert upload is not None and upload.account_id == account.id


async def test_a_new_name_matching_an_existing_account_reuses_it(
    client: AsyncClient, auth_headers: dict, sync_db: Session, demo_data: dict
) -> None:
    existing = demo_data["account"]
    response = await _post(
        client, auth_headers, {"new_account_name": existing.name.upper()}
    )
    assert response.status_code == 201, response.text
    assert response.json()["account_id"] == str(existing.id)
    count = sync_db.execute(
        select(func.count(Account.id)).where(Account.user_id == demo_data["user"].id)
    ).scalar_one()
    assert count == 1


async def test_an_existing_account_can_be_chosen(
    client: AsyncClient, auth_headers: dict, demo_data: dict
) -> None:
    account = demo_data["account"]
    response = await _post(client, auth_headers, {"account_id": str(account.id)})
    assert response.status_code == 201, response.text
    assert response.json()["account_name"] == account.name


async def test_someone_elses_account_reads_as_not_found(
    client: AsyncClient, other_headers: dict, demo_data: dict, sync_db: Session
) -> None:
    response = await _post(client, other_headers, {"account_id": str(demo_data["account"].id)})
    assert response.status_code == 404
    sync_db.expire_all()
    assert sync_db.execute(
        select(func.count(Upload.id)).where(Upload.user_id == demo_data["other"].id)
    ).scalar_one() == 0


async def test_an_unknown_account_type_is_refused(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await _post(
        client, auth_headers, {"new_account_name": "Crypto", "new_account_type": "bitcoin"}
    )
    assert response.status_code == 422


async def test_without_a_choice_the_upload_has_no_account(
    client: AsyncClient, auth_headers: dict
) -> None:
    response = await _post(client, auth_headers, {})
    assert response.status_code == 201, response.text
    assert response.json()["account_id"] is None


async def test_dashboard_splits_spending_by_account(
    client: AsyncClient, auth_headers: dict, demo_data: dict
) -> None:
    data = (await client.get("/api/dashboard", headers=auth_headers)).json()
    assert data["by_account"], data
    assert sum(item["value_cents"] for item in data["by_account"]) == data["total_spend_cents"]
    assert data["by_account"][0]["name"] == demo_data["account"].name


async def test_questions_still_work_once_a_receipt_account_exists(
    client: AsyncClient, auth_headers: dict, sync_db: Session, demo_data: dict
) -> None:
    """Saving a receipt creates a "cash" account. Its type has no question
    phrase, and an unguarded lookup made every question fail afterwards."""
    sync_db.add(
        Account(
            user_id=demo_data["user"].id,
            name="Cash / Receipt Purchases",
            institution="Ledger AI",
            account_type="cash",
            mask="0000",
            currency="USD",
            is_synthetic=True,
        )
    )
    sync_db.commit()
    for question in ("how much did I spend last month", "how much on my checking last month"):
        response = await client.post(
            "/api/analysis/runs", headers=auth_headers, json={"question": question}
        )
        assert response.status_code == 200
        assert "event: error" not in response.text, response.text[-400:]
        assert "event: result" in response.text
