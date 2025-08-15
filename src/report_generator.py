import json
import os
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from pathlib import Path
from .migration_history import MigrationHistoryManager, MigrationSession, ImageMigrationRecord

class ReportGenerator:
    """迁移报告生成器"""
    
    def __init__(self, history_manager: MigrationHistoryManager):
        self.history_manager = history_manager
    
    def format_duration(self, start_time: datetime, end_time: Optional[datetime] = None) -> str:
        """格式化时长"""
        if not end_time:
            end_time = datetime.now()
        duration = end_time - start_time
        total_seconds = int(duration.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        
        if hours > 0:
            return f"{hours}h {minutes}m {seconds}s"
        elif minutes > 0:
            return f"{minutes}m {seconds}s"
        else:
            return f"{seconds}s"
    
    def format_size(self, size_bytes: int) -> str:
        """格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.2f} PB"
    
    def format_throughput(self, bytes_transferred: int, duration_seconds: float) -> str:
        """格式化传输速率"""
        if duration_seconds <= 0:
            return "0 B/s"
        throughput = bytes_transferred / duration_seconds
        return f"{self.format_size(throughput)}/s"
    
    def generate_session_summary(self, session: MigrationSession, images: List[ImageMigrationRecord]) -> Dict[str, Any]:
        """生成会话摘要数据"""
        # 计算会话持续时间
        duration_seconds = 0
        if session.end_time:
            duration_seconds = (session.end_time - session.start_time).total_seconds()
        
        # 统计镜像状态
        status_counts = {'success': 0, 'failed': 0, 'skipped': 0}
        error_summary = {}
        total_layers = 0
        total_bytes = 0
        
        for image in images:
            status_counts[image.status] = status_counts.get(image.status, 0) + 1
            total_layers += image.layers_total
            total_bytes += image.bytes_transferred
            
            if image.status == 'failed' and image.error_message:
                error_type = image.error_message.split(':')[0] if ':' in image.error_message else image.error_message
                error_summary[error_type] = error_summary.get(error_type, 0) + 1
        
        # 计算平均传输速率
        avg_throughput = self.format_throughput(total_bytes, duration_seconds) if duration_seconds > 0 else "0 B/s"
        
        return {
            'session_id': session.session_id,
            'start_time': session.start_time.strftime("%Y-%m-%d %H:%M:%S"),
            'end_time': session.end_time.strftime("%Y-%m-%d %H:%M:%S") if session.end_time else "进行中",
            'duration': self.format_duration(session.start_time, session.end_time),
            'config_file': session.config_file,
            'worker_count': session.worker_count,
            'log_level': session.log_level,
            'total_images': len(images),
            'successful_images': status_counts['success'],
            'failed_images': status_counts['failed'],
            'skipped_images': status_counts['skipped'],
            'success_rate': f"{(status_counts['success'] / len(images) * 100):.1f}%" if images else "0%",
            'total_layers': total_layers,
            'total_bytes_transferred': total_bytes,
            'total_bytes_formatted': self.format_size(total_bytes),
            'average_throughput': avg_throughput,
            'error_summary': error_summary
        }
    
    def generate_json_report(self, session_id: str) -> Dict[str, Any]:
        """生成JSON格式报告"""
        session = self.history_manager.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")
        
        images = self.history_manager.get_session_images(session_id)
        summary = self.generate_session_summary(session, images)
        
        # 详细镜像记录
        image_details = []
        for image in images:
            duration_seconds = 0
            if image.end_time:
                duration_seconds = (image.end_time - image.start_time).total_seconds()
            
            image_details.append({
                'source_image': image.source_image,
                'target_image': image.target_image,
                'status': image.status,
                'start_time': image.start_time.strftime("%Y-%m-%d %H:%M:%S"),
                'end_time': image.end_time.strftime("%Y-%m-%d %H:%M:%S") if image.end_time else None,
                'duration': self.format_duration(image.start_time, image.end_time),
                'error_message': image.error_message,
                'layers_total': image.layers_total,
                'layers_migrated': image.layers_migrated,
                'layers_skipped': image.layers_skipped,
                'bytes_transferred': image.bytes_transferred,
                'bytes_transferred_formatted': self.format_size(image.bytes_transferred),
                'throughput': self.format_throughput(image.bytes_transferred, duration_seconds),
                'manifest_digest': image.manifest_digest
            })
        
        return {
            'report_type': 'migration_report',
            'generated_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            'summary': summary,
            'images': image_details
        }
    
    def generate_markdown_report(self, session_id: str) -> str:
        """生成Markdown格式报告"""
        report_data = self.generate_json_report(session_id)
        summary = report_data['summary']
        images = report_data['images']
        
        md_lines = [
            "# Harbor镜像迁移报告",
            "",
            f"**报告生成时间**: {report_data['generated_at']}",
            "",
            "## 迁移会话概览",
            "",
            f"- **会话ID**: `{summary['session_id']}`",
            f"- **开始时间**: {summary['start_time']}",
            f"- **结束时间**: {summary['end_time']}",
            f"- **持续时间**: {summary['duration']}",
            f"- **配置文件**: `{summary['config_file']}`",
            f"- **并发线程数**: {summary['worker_count']}",
            f"- **日志级别**: {summary['log_level']}",
            "",
            "## 迁移统计",
            "",
            f"- **总镜像数**: {summary['total_images']}",
            f"- **成功迁移**: {summary['successful_images']} ({summary['success_rate']})",
            f"- **失败**: {summary['failed_images']}",
            f"- **跳过**: {summary['skipped_images']}",
            f"- **总层数**: {summary['total_layers']}",
            f"- **传输数据量**: {summary['total_bytes_formatted']}",
            f"- **平均传输速率**: {summary['average_throughput']}",
            ""
        ]
        
        # 错误摘要
        if summary['error_summary']:
            md_lines.extend([
                "## 错误摘要",
                "",
                "| 错误类型 | 发生次数 |",
                "|---------|---------|"
            ])
            for error_type, count in summary['error_summary'].items():
                md_lines.append(f"| {error_type} | {count} |")
            md_lines.append("")
        
        # 镜像迁移详情
        md_lines.extend([
            "## 镜像迁移详情",
            "",
            "| 源镜像 | 目标镜像 | 状态 | 持续时间 | 传输量 | 传输速率 |",
            "|-------|---------|------|---------|--------|----------|"
        ])
        
        for image in images:
            status_emoji = {
                'success': '✅',
                'failed': '❌',
                'skipped': '⏭️'
            }.get(image['status'], '❓')
            
            md_lines.append(
                f"| `{image['source_image']}` | `{image['target_image']}` | "
                f"{status_emoji} {image['status']} | {image['duration']} | "
                f"{image['bytes_transferred_formatted']} | {image['throughput']} |"
            )
        
        # 失败详情
        failed_images = [img for img in images if img['status'] == 'failed']
        if failed_images:
            md_lines.extend([
                "",
                "## 失败详情",
                ""
            ])
            for image in failed_images:
                md_lines.extend([
                    f"### {image['source_image']}",
                    "",
                    f"- **目标镜像**: `{image['target_image']}`",
                    f"- **错误时间**: {image['end_time'] or '未知'}",
                    f"- **错误信息**: {image['error_message'] or '未知错误'}",
                    ""
                ])
        
        md_lines.extend([
            "---",
            "",
            f"*报告由Harbor镜像迁移工具生成于 {report_data['generated_at']}*"
        ])
        
        return "\n".join(md_lines)
    
    def save_report(self, session_id: str, output_dir: str = ".taskmaster/reports", 
                   format: str = "both") -> Dict[str, str]:
        """保存报告到文件"""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_filename = f"migration_report_{session_id}_{timestamp}"
        
        saved_files = {}
        
        if format in ["json", "both"]:
            json_file = output_path / f"{base_filename}.json"
            json_data = self.generate_json_report(session_id)
            with open(json_file, 'w', encoding='utf-8') as f:
                json.dump(json_data, f, indent=2, ensure_ascii=False)
            saved_files['json'] = str(json_file)
        
        if format in ["markdown", "both"]:
            md_file = output_path / f"{base_filename}.md"
            md_content = self.generate_markdown_report(session_id)
            with open(md_file, 'w', encoding='utf-8') as f:
                f.write(md_content)
            saved_files['markdown'] = str(md_file)
        
        return saved_files
    
    def generate_summary_report(self, days: int = 30) -> Dict[str, Any]:
        """生成指定天数内的汇总报告"""
        sessions = self.history_manager.get_recent_sessions(limit=100)  # 获取更多会话用于筛选
        
        # 筛选指定天数内的会话
        cutoff_date = datetime.now() - timedelta(days=days)
        recent_sessions = [s for s in sessions if s.start_time >= cutoff_date]
        
        if not recent_sessions:
            return {
                'period': f"最近{days}天",
                'total_sessions': 0,
                'total_images': 0,
                'success_rate': "0%",
                'total_bytes_transferred': 0,
                'sessions': []
            }
        
        # 统计数据
        total_images = 0
        total_successful = 0
        total_bytes = 0
        session_summaries = []
        
        for session in recent_sessions:
            images = self.history_manager.get_session_images(session.session_id)
            summary = self.generate_session_summary(session, images)
            session_summaries.append(summary)
            
            total_images += summary['total_images']
            total_successful += summary['successful_images']
            total_bytes += summary['total_bytes_transferred']
        
        overall_success_rate = f"{(total_successful / total_images * 100):.1f}%" if total_images > 0 else "0%"
        
        return {
            'period': f"最近{days}天",
            'total_sessions': len(recent_sessions),
            'total_images': total_images,
            'total_successful': total_successful,
            'success_rate': overall_success_rate,
            'total_bytes_transferred': total_bytes,
            'total_bytes_formatted': self.format_size(total_bytes),
            'sessions': session_summaries
        }
