import yaml
from dataclasses import dataclass
from typing import List, Union, Optional, Dict, Any
from urllib.parse import urlparse


class ConfigError(Exception):
	pass


@dataclass
class HarborEndpointConfig:
	url: str
	username: str
	password: str
	insecure: bool = False


@dataclass
class ImageMapping:
	source: str
	target: str
	deployment_name: Optional[str] = None
	container_name: Optional[str] = None


class Config:
	"""配置加载与校验封装。"""

	def __init__(self, data: Dict[str, Any]):
		self._data = data or {}
		self._validate()

	@staticmethod
	def _is_valid_url(url: str) -> bool:
		try:
			o = urlparse(url)
			return o.scheme in ("http", "https") and bool(o.netloc)
		except Exception:
			return False

	def _require(self, obj: Dict[str, Any], key: str, typ):
		if key not in obj:
			raise ConfigError(f"配置缺少必需字段: {key}")
		val = obj[key]
		if not isinstance(val, typ):
			raise ConfigError(f"字段类型错误: {key} 期望 {typ.__name__}")
		return val

	def _validate_endpoint(self, ep: Dict[str, Any], name: str) -> HarborEndpointConfig:
		url = self._require(ep, "url", str).strip()
		if not self._is_valid_url(url):
			raise ConfigError(f"{name}.url 非法，应为 http/https URL: {url}")
		username = self._require(ep, "username", str)
		password = self._require(ep, "password", str)
		insecure = bool(ep.get("insecure", False))
		return HarborEndpointConfig(url=url, username=username, password=password, insecure=insecure)

	def _validate_images(self, images: Any) -> List[Union[str, ImageMapping]]:
		if not isinstance(images, list) or len(images) == 0:
			raise ConfigError("images 必须为非空列表")
		result: List[Union[str, ImageMapping]] = []
		for idx, item in enumerate(images):
			if isinstance(item, str):
				result.append(item)
				continue
			if not isinstance(item, dict):
				raise ConfigError(f"images[{idx}] 必须为字符串或对象")
			source = item.get("source")
			target = item.get("target")
			if not source or not target:
				raise ConfigError(f"images[{idx}] 缺少 source/target")
			result.append(ImageMapping(
				source=str(source),
				target=str(target),
				deployment_name=item.get("deployment_name"),
				container_name=item.get("container_name")
			))
		return result

	def _validate(self) -> None:
		# 根字段
		source_harbor = self._require(self._data, "source_harbor", dict)
		target_harbor = self._require(self._data, "target_harbor", dict)
		images = self._require(self._data, "images", list)

		# 端点校验
		self._source = self._validate_endpoint(source_harbor, "source_harbor")
		self._target = self._validate_endpoint(target_harbor, "target_harbor")

		# 镜像列表校验
		self._images = self._validate_images(images)

	@classmethod
	def from_yaml(cls, path: str) -> "Config":
		try:
			with open(path, "r", encoding="utf-8") as f:
				data = yaml.safe_load(f)
		except Exception as e:
			raise ConfigError(f"加载配置文件失败: {e}")
		return cls(data)

	@property
	def source_harbor(self) -> Dict[str, Any]:
		return {
			"url": self._source.url,
			"username": self._source.username,
			"password": self._source.password,
			"insecure": self._source.insecure,
		}

	@property
	def target_harbor(self) -> Dict[str, Any]:
		return {
			"url": self._target.url,
			"username": self._target.username,
			"password": self._target.password,
			"insecure": self._target.insecure,
		}

	@property
	def images(self) -> List[Union[str, Dict[str, Any]]]:
		# 以 dict/str 形式暴露，尽量兼容现有流程
		items: List[Union[str, Dict[str, Any]]] = []
		for item in self._images:
			if isinstance(item, ImageMapping):
				obj = {"source": item.source, "target": item.target}
				if item.deployment_name:
					obj["deployment_name"] = item.deployment_name
				if item.container_name:
					obj["container_name"] = item.container_name
				items.append(obj)
			else:
				items.append(item)
		return items

	@property
	def data(self) -> Dict[str, Any]:
		return {
			"source_harbor": self.source_harbor,
			"target_harbor": self.target_harbor,
			"images": self.images,
		}

	# 可选项：日志与进度配置（不存在时提供默认值）
	@property
	def log_level(self) -> str:
		options = self._data.get("options", {}) if isinstance(self._data.get("options", {}), dict) else {}
		level = str(options.get("log_level", "INFO")).upper()
		return level if level in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"} else "INFO"

	@property
	def progress_enabled(self) -> bool:
		options = self._data.get("options", {}) if isinstance(self._data.get("options", {}), dict) else {}
		return bool(options.get("progress", True))


