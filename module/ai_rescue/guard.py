import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Tuple


class RescueGuard:
    """Rate limiter & circuit breaker to prevent runaway AI CLI invocations."""

    def __init__(self, state_path: Path = Path('log/ai_rescue/state.json'),
                 max_per_task_24h: int = 2,
                 max_global_24h: int = 5):
        self.state_path = Path(state_path)
        self.max_per_task_24h = max_per_task_24h
        self.max_global_24h = max_global_24h

    def _load(self) -> Dict[str, List[str]]:
        if not self.state_path.exists():
            return {'events': []}
        try:
            data = json.loads(self.state_path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('events'), list):
                return data
        except Exception:
            pass
        return {'events': []}

    def _save(self, data: Dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(self.state_path)

    @staticmethod
    def _prune(events: List[Dict], now: datetime) -> List[Dict]:
        cutoff = now - timedelta(hours=24)
        kept = []
        for item in events:
            try:
                ts = datetime.fromisoformat(item['timestamp'])
                if ts >= cutoff:
                    kept.append(item)
            except Exception:
                continue
        return kept

    def can_trigger(self, task: str, now: datetime = None) -> Tuple[bool, str]:
        now = now or datetime.now()
        data = self._load()
        events = self._prune(data.get('events', []), now)

        if len(events) >= self.max_global_24h:
            return False, f'global 24h limit reached ({len(events)}/{self.max_global_24h})'

        task_count = sum(1 for e in events if e.get('task') == task)
        if task_count >= self.max_per_task_24h:
            return False, f'task {task} 24h limit reached ({task_count}/{self.max_per_task_24h})'

        return True, 'ok'

    def record(self, task: str, status: str, now: datetime = None) -> None:
        now = now or datetime.now()
        data = self._load()
        events = self._prune(data.get('events', []), now)
        events.append({
            'task': task,
            'status': status,
            'timestamp': now.isoformat(timespec='seconds'),
        })
        self._save({'events': events})
