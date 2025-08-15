import json
import sqlite3
import os
import time
from datetime import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from pathlib import Path

@dataclass
class ImageMigrationRecord:
    """单个镜像迁移记录"""
    source_image: str
    target_image: str
    status: str  # 'success', 'failed', 'skipped'
    start_time: datetime
    end_time: Optional[datetime] = None
    error_message: Optional[str] = None
    layers_total: int = 0
    layers_migrated: int = 0
    layers_skipped: int = 0
    bytes_transferred: int = 0
    manifest_digest: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式，处理datetime序列化"""
        data = asdict(self)
        data['start_time'] = self.start_time.isoformat() if self.start_time else None
        data['end_time'] = self.end_time.isoformat() if self.end_time else None
        return data
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ImageMigrationRecord':
        """从字典创建实例，处理datetime反序列化"""
        if isinstance(data['start_time'], str):
            data['start_time'] = datetime.fromisoformat(data['start_time'])
        if data.get('end_time') and isinstance(data['end_time'], str):
            data['end_time'] = datetime.fromisoformat(data['end_time'])
        return cls(**data)

@dataclass
class MigrationSession:
    """迁移会话记录"""
    session_id: str
    start_time: datetime
    end_time: Optional[datetime] = None
    config_file: str = ""
    total_images: int = 0
    successful_images: int = 0
    failed_images: int = 0
    skipped_images: int = 0
    total_bytes_transferred: int = 0
    average_throughput: float = 0.0  # bytes/second
    worker_count: int = 1
    log_level: str = "INFO"
    error_summary: List[str] = None
    
    def __post_init__(self):
        if self.error_summary is None:
            self.error_summary = []
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式"""
        data = asdict(self)
        data['start_time'] = self.start_time.isoformat()
        data['end_time'] = self.end_time.isoformat() if self.end_time else None
        return data
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'MigrationSession':
        """从字典创建实例"""
        if isinstance(data['start_time'], str):
            data['start_time'] = datetime.fromisoformat(data['start_time'])
        if data.get('end_time') and isinstance(data['end_time'], str):
            data['end_time'] = datetime.fromisoformat(data['end_time'])
        return cls(**data)

class MigrationHistoryManager:
    """迁移历史管理器"""
    
    def __init__(self, storage_path: str = ".taskmaster/migration_history", use_sqlite: bool = True):
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.use_sqlite = use_sqlite
        
        if use_sqlite:
            self.db_path = self.storage_path / "migration_history.db"
            self._init_database()
        else:
            self.json_path = self.storage_path / "migration_history.json"
    
    def _init_database(self):
        """初始化SQLite数据库"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS migration_sessions (
                    session_id TEXT PRIMARY KEY,
                    start_time TEXT NOT NULL,
                    end_time TEXT,
                    config_file TEXT,
                    total_images INTEGER,
                    successful_images INTEGER,
                    failed_images INTEGER,
                    skipped_images INTEGER,
                    total_bytes_transferred INTEGER,
                    average_throughput REAL,
                    worker_count INTEGER,
                    log_level TEXT,
                    error_summary TEXT
                )
            ''')
            
            conn.execute('''
                CREATE TABLE IF NOT EXISTS image_migrations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    source_image TEXT,
                    target_image TEXT,
                    status TEXT,
                    start_time TEXT,
                    end_time TEXT,
                    error_message TEXT,
                    layers_total INTEGER,
                    layers_migrated INTEGER,
                    layers_skipped INTEGER,
                    bytes_transferred INTEGER,
                    manifest_digest TEXT,
                    FOREIGN KEY (session_id) REFERENCES migration_sessions (session_id)
                )
            ''')
            
            conn.commit()
    
    def create_session(self, session_id: str, config_file: str = "", worker_count: int = 1, log_level: str = "INFO") -> MigrationSession:
        """创建新的迁移会话"""
        session = MigrationSession(
            session_id=session_id,
            start_time=datetime.now(),
            config_file=config_file,
            worker_count=worker_count,
            log_level=log_level
        )
        
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute('''
                    INSERT INTO migration_sessions 
                    (session_id, start_time, config_file, worker_count, log_level,
                     total_images, successful_images, failed_images, skipped_images,
                     total_bytes_transferred, average_throughput, error_summary)
                    VALUES (?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 0.0, '[]')
                ''', (session.session_id, session.start_time.isoformat(), 
                      session.config_file, session.worker_count, session.log_level))
                conn.commit()
        
        return session
    
    def add_image_record(self, session_id: str, record: ImageMigrationRecord):
        """添加镜像迁移记录"""
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute('''
                    INSERT INTO image_migrations 
                    (session_id, source_image, target_image, status, start_time, end_time,
                     error_message, layers_total, layers_migrated, layers_skipped,
                     bytes_transferred, manifest_digest)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    session_id, record.source_image, record.target_image, record.status,
                    record.start_time.isoformat(), 
                    record.end_time.isoformat() if record.end_time else None,
                    record.error_message, record.layers_total, record.layers_migrated,
                    record.layers_skipped, record.bytes_transferred, record.manifest_digest
                ))
                conn.commit()
        else:
            # JSON文件存储（简化实现）
            history_file = self.json_path
            if history_file.exists():
                with open(history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                data = {'sessions': {}, 'images': []}
            
            data['images'].append({
                'session_id': session_id,
                **record.to_dict()
            })
            
            with open(history_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
    
    def update_session(self, session: MigrationSession):
        """更新会话信息"""
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute('''
                    UPDATE migration_sessions SET
                        end_time = ?, total_images = ?, successful_images = ?,
                        failed_images = ?, skipped_images = ?, total_bytes_transferred = ?,
                        average_throughput = ?, error_summary = ?
                    WHERE session_id = ?
                ''', (
                    session.end_time.isoformat() if session.end_time else None,
                    session.total_images, session.successful_images, session.failed_images,
                    session.skipped_images, session.total_bytes_transferred,
                    session.average_throughput, json.dumps(session.error_summary),
                    session.session_id
                ))
                conn.commit()
        else:
            # JSON文件存储
            history_file = self.json_path
            if history_file.exists():
                with open(history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                data = {'sessions': {}, 'images': []}
            
            data['sessions'][session.session_id] = session.to_dict()
            
            with open(history_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
    
    def get_session(self, session_id: str) -> Optional[MigrationSession]:
        """获取会话信息"""
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute('''
                    SELECT * FROM migration_sessions WHERE session_id = ?
                ''', (session_id,))
                row = cursor.fetchone()
                if row:
                    # 将SQLite行转换为字典
                    columns = [description[0] for description in cursor.description]
                    data = dict(zip(columns, row))
                    data['error_summary'] = json.loads(data.get('error_summary', '[]'))
                    return MigrationSession.from_dict(data)
        else:
            history_file = self.json_path
            if history_file.exists():
                with open(history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    session_data = data.get('sessions', {}).get(session_id)
                    if session_data:
                        return MigrationSession.from_dict(session_data)
        return None
    
    def get_recent_sessions(self, limit: int = 10) -> List[MigrationSession]:
        """获取最近的会话列表"""
        sessions = []
        
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute('''
                    SELECT * FROM migration_sessions 
                    ORDER BY start_time DESC LIMIT ?
                ''', (limit,))
                columns = [description[0] for description in cursor.description]
                for row in cursor.fetchall():
                    data = dict(zip(columns, row))
                    data['error_summary'] = json.loads(data.get('error_summary', '[]'))
                    sessions.append(MigrationSession.from_dict(data))
        else:
            history_file = self.json_path
            if history_file.exists():
                with open(history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    session_list = list(data.get('sessions', {}).values())
                    session_list.sort(key=lambda x: x['start_time'], reverse=True)
                    sessions = [MigrationSession.from_dict(s) for s in session_list[:limit]]
        
        return sessions
    
    def get_session_images(self, session_id: str) -> List[ImageMigrationRecord]:
        """获取会话的所有镜像记录"""
        images = []
        
        if self.use_sqlite:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute('''
                    SELECT * FROM image_migrations WHERE session_id = ?
                    ORDER BY start_time
                ''', (session_id,))
                columns = [description[0] for description in cursor.description]
                for row in cursor.fetchall():
                    data = dict(zip(columns, row))
                    # 移除id字段
                    data.pop('id', None)
                    data.pop('session_id', None)
                    images.append(ImageMigrationRecord.from_dict(data))
        else:
            history_file = self.json_path
            if history_file.exists():
                with open(history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for img in data.get('images', []):
                        if img.get('session_id') == session_id:
                            img_data = img.copy()
                            img_data.pop('session_id', None)
                            images.append(ImageMigrationRecord.from_dict(img_data))
        
        return images
    
    def generate_session_id(self) -> str:
        """生成唯一的会话ID"""
        return f"migration_{int(time.time())}_{os.getpid()}"
