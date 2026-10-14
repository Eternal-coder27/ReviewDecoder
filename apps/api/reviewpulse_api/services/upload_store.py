"""Short-lived Redis staging; Celery receives IDs instead of review text."""

from functools import lru_cache

from redis import Redis

from reviewpulse_api.core.config import get_settings

UPLOAD_TTL_SECONDS = 60 * 60


def _key(job_id: int) -> str:
    return f"reviewpulse:upload:{job_id}"


class RedisUploadStore:
    def __init__(self, client: Redis) -> None:
        self.client = client

    def put(self, job_id: int, media_type: str, payload: bytes) -> None:
        staged = media_type.encode("ascii") + b"\0" + payload
        self.client.setex(_key(job_id), UPLOAD_TTL_SECONDS, staged)

    def get(self, job_id: int) -> tuple[str, bytes] | None:
        staged = self.client.get(_key(job_id))
        if staged is None:
            return None
        if not isinstance(staged, bytes):
            raise RuntimeError("invalid staged upload")
        media_type, payload = staged.split(b"\0", 1)
        return media_type.decode("ascii"), payload

    def delete(self, job_id: int) -> None:
        self.client.delete(_key(job_id))


@lru_cache
def get_upload_store() -> RedisUploadStore:
    return RedisUploadStore(Redis.from_url(get_settings().redis_url))
