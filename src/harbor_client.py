import logging
import base64
import requests
from tqdm import tqdm
from typing import Optional, Dict


logger = logging.getLogger(__name__)


def format_size(size):
	for unit in ['B', 'KB', 'MB', 'GB']:
		if size < 1024.0:
			return f"{size:.2f} {unit}"
		size /= 1024.0
	return f"{size:.2f} TB"


class HarborClient:
	def __init__(self, url, username, password, insecure=False):
		self.url = url.rstrip('/')
		self.username = username
		self.password = password
		self.insecure = insecure
		self.session = requests.Session()
		self.session.verify = not insecure
		self._token_cache: Dict[str, str] = {}

		auth_str = f"{username}:{password}"
		self.auth_header = {
			"Authorization": f"Basic {base64.b64encode(auth_str.encode()).decode()}"
		}

		if not self.check_v2_api():
			raise Exception(f"Harbor {url} 不支持 Docker Registry HTTP API V2")

	def _parse_www_authenticate(self, header: str) -> Dict[str, str]:
		parts = header.split(" ", 1)
		if len(parts) != 2:
			return {}
		# e.g. Bearer realm="...",service="...",scope="..."
		params_str = parts[1]
		result: Dict[str, str] = {}
		for kv in params_str.split(','):
			if '=' in kv:
				k, v = kv.split('=', 1)
				k = k.strip().strip('\"')
				v = v.strip().strip('\"')
				result[k] = v
		return result

	def _get_bearer_token(self, realm: str, service: Optional[str], scope: Optional[str]) -> Optional[str]:
		params = {}
		if service:
			params['service'] = service
		if scope:
			params['scope'] = scope
		headers = {**self.auth_header}
		try:
			resp = self.session.get(realm, headers=headers, params=params)
			if resp.status_code == 200:
				data = resp.json()
				return data.get('token') or data.get('access_token')
		except Exception as e:
			logger.error(f"获取 Bearer token 失败: {e}")
		return None

	def _auth_header_for_scope(self, scope: Optional[str]) -> Dict[str, str]:
		if scope and scope in self._token_cache:
			return {"Authorization": f"Bearer {self._token_cache[scope]}"}
		return {**self.auth_header}

	def _request(self, method: str, url: str, *, headers: Optional[Dict]=None, params: Optional[Dict]=None, data=None, json=None, scope: Optional[str]=None):
		all_headers = {}
		if headers:
			all_headers.update(headers)
		# apply auth
		all_headers.update(self._auth_header_for_scope(scope))
		self.log_request(method, url, headers=all_headers, params=params, data=(data if data is not None else json))
		resp = self.session.request(method=method, url=url, headers=all_headers, params=params, data=data, json=json)
		if resp.status_code == 401 and 'Www-Authenticate' in resp.headers:
			auth_info = self._parse_www_authenticate(resp.headers.get('Www-Authenticate', ''))
			realm = auth_info.get('realm')
			service = auth_info.get('service')
			# prefer header scope; fallback to provided scope
			req_scope = auth_info.get('scope') or scope
			if realm:
				token = self._get_bearer_token(realm, service, req_scope)
				if token and req_scope:
					self._token_cache[req_scope] = token
					all_headers['Authorization'] = f"Bearer {token}"
					resp = self.session.request(method=method, url=url, headers=all_headers, params=params, data=data, json=json)
		return resp

	def check_v2_api(self):
		try:
			url = f"{self.url}/v2/"
			self.log_request('GET', url)
			response = requests.get(url, headers=self.auth_header, verify=not self.insecure)
			return response.status_code in (200, 401)
		except Exception as e:
			logger.error(f"检查 API 版本失败: {e}")
			return False

	def log_request(self, method, url, headers=None, params=None, data=None):
		logger.debug(f"\nAPI 请求: {method} {url}")
		if headers:
			safe_headers = headers.copy()
			if 'Authorization' in safe_headers:
				safe_headers['Authorization'] = 'Basic ***'
			logger.debug(f"Headers: {safe_headers}")
		if params:
			logger.debug(f"Params: {params}")

    def get_manifest(self, repository, tag):
        manifest, _ = self.get_manifest_and_digest(repository, tag)
        return manifest

    def get_manifest_and_digest(self, repository, ref):
        if '/' in repository:
            domain_parts = repository.split('/', 1)
            if '.' in domain_parts[0]:
                repository = domain_parts[1]
        headers = {
            "Accept": "application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json",
            "Content-Type": "application/vnd.docker.distribution.manifest.v2+json",
        }
        scope = f"repository:{repository}:pull"
        url = f"{self.url}/v2/{repository}/manifests/{ref}"
        resp = self._request('GET', url, headers=headers, scope=scope)
        if resp.status_code != 200:
            logger.error(f"Response: {resp.status_code} - {resp.text}")
            return None, None
        content_type = resp.headers.get('Content-Type', '')
        digest_header = resp.headers.get('Docker-Content-Digest')
        data = resp.json()
        # If manifest list, pick linux/amd64 if available
        if 'manifest.list.v2+json' in content_type or ('manifests' in data and isinstance(data['manifests'], list)):
            chosen = None
            for m in data.get('manifests', []):
                platform = m.get('platform', {})
                if platform.get('os') == 'linux' and platform.get('architecture') == 'amd64':
                    chosen = m
                    break
            if not chosen and data.get('manifests'):
                chosen = data['manifests'][0]
            if chosen:
                chosen_digest = chosen.get('digest')
                if chosen_digest:
                    # Fetch the concrete manifest
                    headers2 = {
                        "Accept": "application/vnd.docker.distribution.manifest.v2+json",
                    }
                    url2 = f"{self.url}/v2/{repository}/manifests/{chosen_digest}"
                    resp2 = self._request('GET', url2, headers=headers2, scope=scope)
                    if resp2.status_code == 200:
                        return resp2.json(), resp2.headers.get('Docker-Content-Digest')
                    logger.error(f"获取具体 manifest 失败: {resp2.status_code} - {resp2.text}")
                    return None, None
        return data, digest_header

    def head_manifest_digest(self, repository, ref):
        if '/' in repository:
            domain_parts = repository.split('/', 1)
            if '.' in domain_parts[0]:
                repository = domain_parts[1]
        headers = {
            "Accept": "application/vnd.docker.distribution.manifest.v2+json",
        }
        scope = f"repository:{repository}:pull"
        url = f"{self.url}/v2/{repository}/manifests/{ref}"
        resp = self._request('HEAD', url, headers=headers, scope=scope)
        if resp.status_code in (200,):
            return resp.headers.get('Docker-Content-Digest')
        return None

	def get_blob(self, repository, digest):
		logger.info(f"正在使用仓库地址: {self.url} 下载 blob")
		if '/' in repository:
			domain_parts = repository.split('/', 1)
			if '.' in domain_parts[0]:
				repository = domain_parts[1]
        url = f"{self.url}/v2/{repository}/blobs/{digest}"
        response = self._request('GET', url, scope=f"repository:{repository}:pull")
		if response.status_code != 200:
			logger.error(f"Response: {response.status_code} - {response.text}")
			return None
		return response

	def check_blob_exists(self, repository, digest):
		if '/' in repository:
			domain_parts = repository.split('/', 1)
			if '.' in domain_parts[0]:
				repository = domain_parts[1]
		url = f"{self.url}/v2/{repository}/blobs/{digest}"
		response = self._request('HEAD', url, scope=f"repository:{repository}:pull")
		status = response.status_code
		if status == 200:
			logger.info(f"  [OK] 目标仓库检查结果: 已存在")
			logger.info(f"    - 仓库: {repository}")
			logger.info(f"    - 层ID: {digest[:12]}...")
			if 'Content-Length' in response.headers:
				size = int(response.headers['Content-Length'])
				logger.info(f"    - 大小: {format_size(size)}")
		elif status == 404:
			logger.info(f"  [MISS] 目标仓库检查结果: 不存在")
			logger.info(f"    - 仓库: {repository}")
			logger.info(f"    - 层ID: {digest[:12]}...")
		else:
			logger.warning(f"  [ERROR] 目标仓库检查结果: 异常 (状态码: {status})")
			logger.warning(f"    - 响应: {response.text}")
		return status == 200

	def upload_blob(self, repository, digest, data):
		if '/' in repository:
			domain_parts = repository.split('/', 1)
			if '.' in domain_parts[0]:
				repository = domain_parts[1]
		url = f"{self.url}/v2/{repository}/blobs/uploads/"
		headers = {
			"Content-Type": "application/octet-stream",
		}
		scope = f"repository:{repository}:push,pull"
		response = self._request('POST', url, headers=headers, scope=scope)
		if response.status_code != 202:
			logger.error(f"Response: {response.status_code} - {response.text}")
			return False
		location = response.headers.get('Location')
		if not location:
			logger.error("未获取到上传URL")
			return False
		upload_url = f"{location}&digest={digest}"
		headers = {
			"Content-Type": "application/octet-stream",
		}
		total_size = len(data)
		with tqdm(total=total_size, unit='B', unit_scale=True, desc=f"上传 {digest[:12]}") as pbar:
			response = self._request('PUT', upload_url, headers=headers, data=data, scope=scope)
			pbar.update(total_size)
		if response.status_code != 201:
			logger.error(f"Response: {response.status_code} - {response.text}")
		return response.status_code == 201

	def upload_manifest(self, repository, tag, manifest):
		if '/' in repository:
			domain_parts = repository.split('/', 1)
			if '.' in domain_parts[0]:
				repository = domain_parts[1]
		url = f"{self.url}/v2/{repository}/manifests/{tag}"
		headers = {
			"Content-Type": "application/vnd.docker.distribution.manifest.v2+json",
		}
		scope = f"repository:{repository}:push,pull"
		response = self._request('PUT', url, headers=headers, json=manifest, scope=scope)
		if response.status_code != 201:
			logger.error(f"Response: {response.status_code} - {response.text}")
		return response.status_code == 201

	def upload_config_blob(self, repository, digest, data):
		if '/' in repository:
			domain_parts = repository.split('/', 1)
			if '.' in domain_parts[0]:
				repository = domain_parts[1]
		logger.debug(f"开始上传配置文件: {digest[:12]}...")
		check_url = f"{self.url}/v2/{repository}/blobs/{digest}"
		logger.debug(f"检查配置是否存在: {check_url}")
		try:
			check_response = self._request('HEAD', check_url, scope=f"repository:{repository}:pull")
			if check_response.status_code == 200:
				logger.info(f"配置文件已存在: {digest[:12]}")
				return True
			url = f"{self.url}/v2/{repository}/blobs/uploads/"
			headers = {"Content-Length": "0"}
			logger.debug(f"初始化上传: POST {url}")
			response = self._request('POST', url, headers=headers, scope=f"repository:{repository}:push,pull")
			if response.status_code != 202:
				logger.error(f"初始化上传失败: {response.status_code} - {response.text}")
				return False
			location = response.headers.get('Location')
			if not location:
				logger.error("未获取到上传 URL")
				return False
			if not location.startswith('http'):
				if location.startswith('/'):
					location = f"{self.url}{location}"
				else:
					location = f"{self.url}/{location}"
			upload_url = f"{location}&digest={digest}"
			logger.debug(f"上传 URL: {upload_url}")
			upload_headers = {
				"Content-Type": "application/vnd.docker.container.image.v1+json",
			}
			logger.info(f"上传配置文件 ({format_size(len(data))})...")
			logger.debug(f"PUT {upload_url}")
			upload_response = self._request('PUT', upload_url, headers=upload_headers, data=data, scope=f"repository:{repository}:push,pull")
			if upload_response.status_code not in (201, 202):
				logger.error(f"上传失败: {upload_response.status_code}")
				logger.error(f"响应内容: {upload_response.text}")
				logger.error(f"响应头: {upload_response.headers}")
				return False
			logger.info(f"配置文件上传成功: {digest[:12]}")
			return True
		except requests.exceptions.RequestException as e:
			logger.error(f"上传过程中发生错误: {e}")
			return False


