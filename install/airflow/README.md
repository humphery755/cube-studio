# dev：本地一键起 Airflow（对接 cube-studio ETL 调度）

用法（对齐仓库 install/docker/ 风格）：

```bash
cd install/airflow
docker compose up -d          # 起 airflow-webserver :8081（2.9.x，standalone 初始化）
```

接入平台三步：

1. **起 Airflow**（上方 compose，dags 卷已挂载本目录的 `cube_studio_dag_factory.py` + `dag_spec.py`）；
2. **配置工厂拉取源**：compose 默认传 `CUBE_STUDIO_API=http://host.docker.internal:8080`（宿主机后端），
   平台账号改 `CUBE_STUDIO_API_USER/PWD`（configs 接口为登录态只读）；
3. **平台侧接入**：根目录 `.env.local` 追加三键后重启 dev 后端：
   ```
   AIRFLOW_HOST=http://127.0.0.1:8081
   AIRFLOW_USER=admin
   AIRFLOW_PASSWD=admin
   ```
   ETL 流水线列表页的「提交」按钮即出现（AIRFLOW_HOST 空则不渲染——无后端不提供假入口）。

验证闭环：平台建 ETL 流水线（airflow 引擎、任务 task-config 带参数）→ 提交 →
Airflow UI（http://127.0.0.1:8081）出现 `cs-{pipeline}-{task}` DAG → dagRun 触发 → 删除流水线 → DAG 消失。

prod 部署用 `kubernetes.yaml`（webserver+scheduler+postgres + 工厂文件 ConfigMap）。
