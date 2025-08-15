import os
import json
import logging
from datetime import datetime
from .harbor_client import HarborClient
from .migration_history import ImageMigrationRecord
from tqdm import tqdm


logger = logging.getLogger(__name__)


def format_size(size):
	for unit in ['B', 'KB', 'MB', 'GB']:
		if size < 1024.0:
			return f"{size:.2f} {unit}"
		size /= 1024.0
	return f"{size:.2f} TB"


def migrate_image(source_client: HarborClient, target_client: HarborClient, image_name: str, progress_enabled: bool = True, history_manager=None, session_id: str = None) -> bool:
	repository, tag = image_name.split(':') if ':' in image_name else (image_name, 'latest')
	# 支持移除源域名前缀
	if '/' in repository:
		domain_parts = repository.split('/', 1)
		if '.' in domain_parts[0]:
			source_domain = source_client.url.split('://')[-1].split('/')[0]
			if domain_parts[0] == source_domain:
				repository = domain_parts[1]
	return _migrate_core(source_client, target_client, repository, repository, tag, None, progress_enabled, history_manager, session_id, image_name, image_name)


def migrate_image_with_target(source_client: HarborClient, target_client: HarborClient, source_image: str, target_image: str, progress_enabled: bool = True, history_manager=None, session_id: str = None) -> bool:
	# 解析源
	source_parts = source_image.split(':')
	source_repository = source_parts[0]
	source_tag = source_parts[1] if len(source_parts) > 1 else 'latest'
	if '/' in source_repository:
		domain_parts = source_repository.split('/', 1)
		if '.' in domain_parts[0]:
			source_repository = domain_parts[1]
	# 解析目标
	target_parts = target_image.split(':')
	target_repository = target_parts[0]
	target_tag = target_parts[1] if len(target_parts) > 1 else 'latest'
	if '/' in target_repository:
		domain_parts = target_repository.split('/', 1)
		if '.' in domain_parts[0]:
			target_repository = domain_parts[1]
	return _migrate_core(source_client, target_client, source_repository, target_repository, source_tag, target_tag, progress_enabled, history_manager, session_id, source_image, target_image)


def _migrate_core(source_client: HarborClient, target_client: HarborClient, source_repo: str, target_repo: str, source_tag: str, target_tag: str = None, progress_enabled: bool = True, history_manager=None, session_id: str = None, source_image: str = None, target_image: str = None) -> bool:
	if target_tag is None:
		target_tag = source_tag
	
	# 创建迁移记录
	record = None
	if history_manager and session_id:
		record = ImageMigrationRecord(
			source_image=source_image or f"{source_repo}:{source_tag}",
			target_image=target_image or f"{target_repo}:{target_tag}",
			status="in_progress",
			start_time=datetime.now()
		)
	
	logger.info("\n" + "="*80)
	logger.info("[任务开始] 镜像迁移")
	logger.info("="*80)
	logger.info(f"源: {source_repo}:{source_tag} -> 目标: {target_repo}:{target_tag}")

	try:
		# 获取 manifest
		manifest, src_manifest_digest = source_client.get_manifest_and_digest(source_repo, source_tag)
		if not manifest:
			logger.error("获取 Manifest 失败")
			if record:
				record.status = "failed"
				record.error_message = "获取 Manifest 失败"
				record.end_time = datetime.now()
				history_manager.add_image_record(session_id, record)
			return False

		if record:
			record.manifest_digest = src_manifest_digest

		# 检查目标端是否已存在相同 manifest
		tgt_digest = target_client.head_manifest_digest(target_repo, target_tag)
		if tgt_digest and src_manifest_digest and tgt_digest == src_manifest_digest:
			logger.info("目标端已存在相同 manifest，跳过整个镜像")
			if record:
				record.status = "skipped"
				record.end_time = datetime.now()
				history_manager.add_image_record(session_id, record)
			return True

		# 处理 layers
		layers = manifest.get('layers', [])
		total_layers = len(layers)
		migrated_layers = 0
		skipped_layers = 0
		total_bytes = 0

		if record:
			record.layers_total = total_layers

		missing_digests = []
		for layer in layers:
			digest = layer['digest']
			size = layer.get('size', 0)
			if target_client.check_blob_exists(target_repo, digest):
				skipped_layers += 1
				logger.debug(f"层 {digest[:12]}... 已存在，跳过")
			else:
				missing_digests.append((digest, size))

		if missing_digests:
			from concurrent.futures import ThreadPoolExecutor, as_completed
			pbar = tqdm(total=len(missing_digests), unit='layer', desc=f"上传缺失层 -> {target_repo}:{target_tag}", disable=not progress_enabled)
			
			def process_layer(digest_size_tuple) -> tuple:
				digest, size = digest_size_tuple
				blob_response = source_client.get_blob(source_repo, digest)
				if not blob_response:
					return False, 0
				ok = target_client.upload_blob(target_repo, digest, blob_response.content)
				if ok:
					pbar.update(1)
					return True, size
				return False, 0
			
			with ThreadPoolExecutor(max_workers=min(4, len(missing_digests))) as ex:
				futures = [ex.submit(process_layer, ds) for ds in missing_digests]
				for fut in as_completed(futures):
					ok, bytes_transferred = fut.result()
					if not ok:
						pbar.close()
						if record:
							record.status = "failed"
							record.error_message = "上传层失败"
							record.end_time = datetime.now()
							history_manager.add_image_record(session_id, record)
						return False
					migrated_layers += 1
					total_bytes += bytes_transferred
			pbar.close()

		# 配置 blob
		config_digest = manifest['config']['digest']
		config_size = manifest['config'].get('size', 0)
		if not target_client.check_blob_exists(target_repo, config_digest):
			config_blob = source_client.get_blob(source_repo, config_digest)
			if not config_blob:
				if record:
					record.status = "failed"
					record.error_message = "下载配置失败"
					record.end_time = datetime.now()
					history_manager.add_image_record(session_id, record)
				return False
			if not target_client.upload_blob(target_repo, config_digest, config_blob.content):
				if record:
					record.status = "failed"
					record.error_message = "上传配置失败"
					record.end_time = datetime.now()
					history_manager.add_image_record(session_id, record)
				return False
			total_bytes += config_size
		else:
			logger.debug(f"配置 {config_digest[:12]}... 已存在，跳过")

		# 上传 manifest
		if not target_client.upload_manifest(target_repo, target_tag, manifest):
			if record:
				record.status = "failed"
				record.error_message = "上传 manifest 失败"
				record.end_time = datetime.now()
				history_manager.add_image_record(session_id, record)
			return False

		logger.info("迁移成功")
		
		# 更新记录
		if record:
			record.status = "success"
			record.end_time = datetime.now()
			record.layers_migrated = migrated_layers
			record.layers_skipped = skipped_layers
			record.bytes_transferred = total_bytes
			history_manager.add_image_record(session_id, record)
		
		return True
	
	except Exception as e:
		logger.error(f"迁移过程中发生异常: {e}")
		if record:
			record.status = "failed"
			record.error_message = str(e)
			record.end_time = datetime.now()
			history_manager.add_image_record(session_id, record)
		return False


