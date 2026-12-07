"""Account-related endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from astreum.consensus.block.encoding.decode import get_block_from_storage
from astreum.expression import ZERO32

from .deps import require_node, hex_encode

router = APIRouter()


def _serialize_account(account) -> dict:
    """Serialize an account to a JSON-compatible dict."""
    return {
        "balance": account.balance,
        "code_hash": account.code_hash.hex(),
        "counter": account.counter,
        "data_hash": account.data_hash.hex(),
        "channels_hash": account.channels_hash.hex(),
        "auth_algo": hex_encode(account.auth_algo),
        "auth_algo_block": hex_encode(account.auth_algo_block),
        "auth_key": hex_encode(account.auth_key),
    }


@router.get("/block/{block_id}/account/{address}")
def get_block_account(block_id: str, address: str, node=Depends(require_node)):
    """Return account state as of a specific block."""
    try:
        block_bytes = bytes.fromhex(block_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid hex block id")
    try:
        adr_bytes = bytes.fromhex(address)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid hex account address")

    try:
        block = get_block_from_storage(node, block_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if block.accounts_hash is None or block.accounts_hash == ZERO32:
        raise HTTPException(status_code=404, detail="Block has no accounts")

    accounts = block.accounts
    if accounts is None:
        raise HTTPException(status_code=404, detail="Block has no accounts")
    try:
        account = accounts.get_account(adr_bytes, node)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load account: {exc}")

    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")

    return _serialize_account(account)
