class RedisKeys:
    @staticmethod
    def dedup_url(url_hash: str) -> str:
        return f"dedup:url:{url_hash}"

    @staticmethod
    def dedup_content(content_hash: str) -> str:
        return f"dedup:content:{content_hash}"

    @staticmethod
    def run_lock(run_type: str = "weekly") -> str:
        return f"run:lock:{run_type}"

    @staticmethod
    def run_state(run_uuid: str) -> str:
        return f"run:state:{run_uuid}"

    @staticmethod
    def run_cursor(source_id: int) -> str:
        return f"run:cursor:{source_id}"

    @staticmethod
    def global_next_ts() -> str:
        return "ratelimit:global:next_ts"

    @staticmethod
    def host_next_ts(host: str) -> str:
        return f"ratelimit:host:{host}:next_ts"
