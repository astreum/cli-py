"""Block endpoints — by hash and by height."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException

from astreum.consensus.block.encoding.decode import get_block_from_storage
from astreum.consensus.block.rate import calculate_discount_rate

from .deps import require_node, hex_encode

router = APIRouter()


def _serialize_block(block, node=None) -> dict:
    try:
        astreum_rate = calculate_discount_rate(block, node)
    except (ValueError, ZeroDivisionError):
        astreum_rate = None
    if astreum_rate == 0.0 and (
        block.previous_block is None
        or block.previous_block.statistics is None
        or block.previous_block.statistics.weighted_balance <= 0
    ):
        astreum_rate = None

    return {
        "id": hex_encode(block.expr_id),
        "chain_id": block.chain_id,
        "height": block.height,
        "previous_block_hash": hex_encode(block.previous_block_hash),
        "timestamp": block.timestamp,
        "validation_difficulty": block.validation_difficulty,
        "storage_difficulty": block.storage_difficulty,
        "accounts_hash": hex_encode(block.accounts_hash),
        "transactions_hash": hex_encode(block.transactions_hash),
        "receipts_hash": hex_encode(block.receipts_hash),
        "validator_public_key_bytes": hex_encode(block.validator_public_key_bytes),
        "nonce": block.nonce,
        "total_transaction_fee": block.total_transaction_fee,
        "total_base_fee": block.total_base_fee,
        "total_storage_fee": block.total_storage_fee,
        "transaction_count": block.transaction_count,
        "statistics": asdict(block.statistics) if block.statistics else None,
        "body_hash": hex_encode(block.body_hash),
        "signature": hex_encode(block.signature),
        "astreum_rate": astreum_rate,
    }


@router.get("/block/{block_id}")
def get_block(block_id: str, node=Depends(require_node)):
    """Return full block data by its expr hash."""
    try:
        block_bytes = bytes.fromhex(block_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid hex block id")

    try:
        block = get_block_from_storage(node, block_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return _serialize_block(block, node)


@router.get("/block")
def get_block_by_height(height: int, node=Depends(require_node)):
    """Return full block data by chain height."""
    from astreum import get_block as _get_block

    block = _get_block(node, height=height)
    if block is None:
        raise HTTPException(
            status_code=404, detail=f"Block at height {height} not found"
        )

    return _serialize_block(block, node)
