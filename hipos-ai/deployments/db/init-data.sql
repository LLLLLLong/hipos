-- =====================================================================
-- hipos AI 开源初始化参考数据 (PostgreSQL data-only)
--
-- 用途:贡献者/演示环境跑完 alembic 迁移建表后,一行 psql 导入即可得到
--      与 `python -m src.seed` 完全一致的参考数据(角色/权限/菜单/账号/
--      内置模型/网关计价/提示词/内置 Agent/示例连接器/工单触发规则)。
--
-- 生成方式(可重复、无需手改):
--   make db-export-init
--   内部:临时空库 → alembic upgrade head → python -m src.seed
--         → pg_dump --data-only → 删除临时库。
--
-- 适用前提:目标库 schema 已迁移到本文件 alembic_version 记录的版本
--          (文件末段 COPY public.alembic_version 的 version_num);
--          含空表 COPY(导入零行,无害)。
--
-- 安全声明:
--   - 零密钥:所有模型均为内置(keyless),网关/系统配置仅含档位与开关;
--   - 默认账号 admin/hipos · user/hipos(admin 置 must_change_password,
--     首登强制改密);
--   - 本文件由代码重建,不含任何开发期真实数据,可放心入库开源。
--
-- 导入(已建表时):
--   docker compose exec -T db psql -U hipos -d hipos \
--     < hipos-ai/deployments/db/init-data.sql
-- =====================================================================
--
--
-- PostgreSQL database dump
--

\restrict yFzZMzNsiGG2APkbJQ2CrEZM4zRnqXd0MnaDmi30ZKFd6gGwuIZv29Od3iJqdfR

-- Dumped from database version 16.15
-- Dumped by pg_dump version 16.15

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Data for Name: agent_configs; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.agent_configs (id, agent_id, name, icon, description, tools, model, gradient, is_builtin, is_active, priority, created_at, updated_at, flow_definition, code) FROM stdin;
1	rag_qa	RAG 问答助手	R	基于知识库的检索增强问答	["json_parser", "current_time"]	deepseek-v4-flash	#557fff,#0043ad	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-RAG_QA
2	code_review	代码审查 Bot	C	自动审查代码质量与安全	["json_parser"]	deepseek-v4-flash	#1467e3,#557fff	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-CODE_REVIEW
3	data_analysis	数据分析 Agent	D	智能数据统计与可视化分析	["calculator", "json_parser"]	deepseek-v4-flash	#0057da,#1467e3	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-DATA_ANALYSIS
4	translator	文档翻译助手	T	多语言文档翻译与润色	[]	deepseek-v4-flash	#0043ad,#002e7d	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-TRANSLATOR
5	sql_agent	SQL 查询 Agent	S	自然语言转 SQL 并执行	["json_parser", "calculator"]	deepseek-v4-flash	#557fff,#002e7d	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-SQL_AGENT
6	monitor	竞品监控 Bot	M	自动化竞品信息采集分析	["current_time"]	deepseek-v4-flash	#002e7d,#557fff	t	t	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	\N	AGT-MONITOR
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.users (id, username, email, hashed_password, full_name, is_active, created_at, updated_at, code, must_change_password) FROM stdin;
3e32eea6-80dc-49f8-92ee-aa061f09f870	admin	admin@hipos.ai	$2b$12$Gw/6WBDM2D4MSfDWloOaee8tQ/V1Wgr37gjGXH8Mbpz/m0fKnQx2.	管理员	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	USR-20260909-0F4C	t
d14d32a3-b877-4e0e-926a-8f0b2cb974c2	user	user@hipos.ai	$2b$12$XSegLKHgcupxa9XfmUps3eEvc9T5VnJOGTjihK0xP6sXfUwJVii9W	普通用户	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	USR-20260909-74EE	f
\.


--
-- Data for Name: agent_service_accounts; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.agent_service_accounts (id, owner_id, name, api_key_hash, key_prefix, scopes, is_active, description, created_at, last_used_at) FROM stdin;
\.


--
-- Data for Name: agent_states; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.agent_states (id, user_id, task_id, status, messages, checkpoint, result, error, iterations, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: alembic_version; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.alembic_version (version_num) FROM stdin;
90617b7ff013
\.


--
-- Data for Name: api_keys; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.api_keys (id, user_id, name, key_hash, key_prefix, scopes, expires_at, is_active, last_used_at, created_at) FROM stdin;
\.


--
-- Data for Name: audit_logs; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.audit_logs (id, user_id, action, resource, resource_id, detail, ip_address, user_agent, status, created_at) FROM stdin;
\.


--
-- Data for Name: collections; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.collections (id, name, description, is_active, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: collection_access; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.collection_access (id, collection_id, principal_kind, principal_id, created_at) FROM stdin;
\.


--
-- Data for Name: connectors; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.connectors (id, name, description, type, base_url, auth_type, auth_config, field_map, is_active, created_at, updated_at, code) FROM stdin;
0bbd0309-0a59-42ef-a61f-c4f0cb37c218	客服工单系统(mock)	假数据：模拟外部客服工单系统	rest	http://localhost:8500/api/v1/mock	none	{}	{}	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	CS-MOCK
\.


--
-- Data for Name: work_flows; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.work_flows (id, code, name, description, flow_definition, status, is_active, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: connector_action_grants; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.connector_action_grants (id, workflow_id, connector_id, action_code, max_danger, created_at) FROM stdin;
\.


--
-- Data for Name: connector_actions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.connector_actions (id, connector_id, code, name, description, method, path, params_schema, danger, idempotent, output_fields, is_active, created_at) FROM stdin;
\.


--
-- Data for Name: workflow_executions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.workflow_executions (id, workflow_id, user_id, status, inputs, output, steps, duration_ms, error, created_at, total_tokens, cost_estimate, resume_state, pending_info) FROM stdin;
\.


--
-- Data for Name: connector_calls; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.connector_calls (id, connector_id, workflow_id, execution_id, status, request_payload, response_payload, http_status, error, duration_ms, created_at, callback_token, ticket_no, action_id, action_code, idempotency_key) FROM stdin;
\.


--
-- Data for Name: conversations; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.conversations (id, user_id, title, is_pinned, is_deleted, message_count, last_message_at, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: documents; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.documents (id, user_id, filename, file_type, file_size, content, status, error_message, is_deleted, created_at, updated_at, file_path, collection_id, chunk_size, chunk_overlap, chunks_total, chunks_indexed, code) FROM stdin;
\.


--
-- Data for Name: document_chunks; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.document_chunks (id, doc_id, chunk_index, content, embedding, chunk_size, chunk_overlap, created_at) FROM stdin;
\.


--
-- Data for Name: messages; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.messages (id, conversation_id, role, content, attachments, citations, created_at, is_deleted, think_content, steps, attachment_ids, seq, model, agent, think_seconds) FROM stdin;
\.


--
-- Data for Name: feedback; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.feedback (id, user_id, message_id, conversation_id, rating, comment, category, resolved, created_at) FROM stdin;
\.


--
-- Data for Name: gateway_config; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.gateway_config (id, smart_route, failover, route_rules, fallback_chain, model_pricing, latency_threshold_ms, experiment) FROM stdin;
1	t	t	{"simple": "deepseek-v4-flash", "default": "deepseek-v4-flash", "complex": "deepseek-v4-flash"}	{}	{"deepseek-v4-flash": {"input": 0.28, "output": 0.42}, "deepseek-v4-pro": {"input": 0.55, "output": 2.19}, "gpt-4o-mini": {"input": 0.15, "output": 0.6}, "gpt-4o": {"input": 2.5, "output": 10.0}, "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0}}	10000	{"enabled": false, "split_ratio": 0.3, "experiment_model": "", "control_model": ""}
\.


--
-- Data for Name: login_attempts; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.login_attempts (id, key, failed_count, locked_until, updated_at) FROM stdin;
\.


--
-- Data for Name: menus; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.menus (id, serial, code, name, path, icon, sort_order, is_active, created_at, updated_at, parent_id, parent_ids) FROM stdin;
9a39cd2c-d5ee-4858-934c-90d561727883	MEN-20260909-0120	dashboard	工作台	/dashboard	dashboard	1	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
48276075-49f8-4e74-9d20-ff67e7d995be	MEN-20260909-774F	usage	用量统计	/usage	usage	2	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
8504903b-f6e1-41db-81a1-cad3a93ba17d	MEN-20260909-39E8	chat	AI 对话	/chatbot	chat	3	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
8282dd44-d41e-4cf7-9594-3907fa7d18ae	MEN-20260909-2A08	workflow	工作流	/workflow	workflow	4	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
306b6b7f-d3bd-4353-9991-b6cab2bf251c	MEN-20260909-B550	connectors	外部系统	/connectors	connectors	5	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
e924f89d-f81a-4dd5-b231-475cba55e33a	MEN-20260909-B2BA	agents	智能体	/agents	agents	6	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
396cff92-018e-49d5-8765-0b3f2c2027d7	MEN-20260909-BC35	skills	技能管理	/skills	skills	7	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
014e5224-6b75-40b3-b99a-2d01bffd7db3	MEN-20260909-2C02	documents	知识库	/documents	documents	8	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
3022f1e1-3f6e-4cfa-9165-49f1f8f7f88e	MEN-20260909-7225	prompts	提示词	/prompts	prompts	9	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
b11c54c4-0f7a-424d-95c8-d95676b9acca	MEN-20260909-3FB1	models	模型网关	/models	models	10	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
a3ab9575-303e-42df-b384-c224e845fe00	MEN-20260909-6F93	users	用户管理	/users	users	11	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
dc7bfc9c-3295-4632-9c9a-4bf6d8a1592f	MEN-20260909-7D68	permissions	权限管理	/permissions	permissions	12	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
37e8fd86-de8c-4417-8463-cc4893fa13b2	MEN-20260909-DCA3	audit	审计日志	/audit	audit	13	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
1d7ef2e4-5bca-4b96-8412-4e37a78110a8	MEN-20260909-D5D4	settings	系统设置	/settings	settings	14	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
9f668756-9594-48a9-9c68-c192ee54aa4c	MEN-20260909-FEEB	doctor	环境自检	/doctor	doctor	15	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
b3286b8d-505a-4c6a-9840-eb92f25219e4	MEN-20260909-1DE8	menus	菜单管理	/menus	menus	16	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	0	0
\.


--
-- Data for Name: model_configs; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.model_configs (id, model_id, name, provider, is_builtin, is_active, api_base_url, context_window, pricing, priority, created_at, updated_at, code, api_key) FROM stdin;
ebab0569-891a-41dd-bdbd-eef62bb08933	deepseek-v4-flash	DeepSeek V4	deepseek	t	t	\N	131072	$0.28/$0.42 per 1M tokens	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	MDL-5BDB	\N
39d72ef3-1002-4cb0-93fa-73bb3f0d9a36	deepseek-v4-pro	DeepSeek V4 Pro	deepseek	t	t	\N	65536	$0.55/$2.19 per 1M tokens	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	MDL-B672	\N
20cbd579-fb04-4b4a-a99e-180a936248da	claude-sonnet-4-20250514	Claude Sonnet 4	anthropic	t	t	\N	200000	$3/$15 per 1M tokens	1	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	MDL-9ABF	\N
\.


--
-- Data for Name: permissions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.permissions (id, code, description, created_at, serial, menu_id) FROM stdin;
152ff98d-1cb6-4415-a500-0cca82812c42	conversation:read	查看对话	2026-09-09 08:48:38.935394	PER-20260909-D6E9	\N
4ee6dbe1-f835-4632-a40c-6c5c0d34e526	conversation:create	创建对话	2026-09-09 08:48:38.935394	PER-20260909-7533	\N
f601cf61-9f90-432f-ac3f-851655a0e593	conversation:update	重命名/置顶对话	2026-09-09 08:48:38.935394	PER-20260909-6538	\N
135d3d72-719f-4e2a-8109-accee62448a9	conversation:delete	删除对话	2026-09-09 08:48:38.935394	PER-20260909-ED93	\N
55322c06-5945-40b6-bd50-7c1bb7527a0c	chat:read	查看对话消息	2026-09-09 08:48:38.935394	PER-20260909-051B	\N
2a148f64-0cc8-4fe6-9385-c49e40641d53	chat:write	发送对话消息	2026-09-09 08:48:38.935394	PER-20260909-5FE0	\N
99b8b1f2-e211-4c2b-93e5-cec042806650	agent:write	执行智能体任务（agent:run/supervisor，scope 契约联动）	2026-09-09 08:48:38.935394	PER-20260909-DDD4	\N
441b92d9-f3bb-4d40-9f5c-c0906806290a	user:read	查看用户	2026-09-09 08:48:38.935394	PER-20260909-3C38	\N
dd2660d3-ecd5-4b55-b69f-dad147cdee51	user:create	创建用户	2026-09-09 08:48:38.935394	PER-20260909-75A7	\N
aef408d2-33cb-4ec2-98ab-d98c32e9dc06	user:update	更新用户	2026-09-09 08:48:38.935394	PER-20260909-1A22	\N
239df0e2-44fd-414e-8395-3abac62330cc	user:delete	删除用户	2026-09-09 08:48:38.935394	PER-20260909-C531	\N
21646294-71cc-4030-8374-f20b3bf63a8c	user:write	管理用户（角色分配/密码重置）	2026-09-09 08:48:38.935394	PER-20260909-43AA	\N
79f49c48-fa5c-43e0-8522-e4b17f842c91	api_key:manage	管理 API Key	2026-09-09 08:48:38.935394	PER-20260909-8EB9	\N
a79b4df3-1f66-4321-bf9d-f121afb04c27	system:admin	系统管理	2026-09-09 08:48:38.935394	PER-20260909-C3BB	\N
cd62e396-326d-4648-a5cc-3bac3af3cdc7	workflow:read	查看工作流	2026-09-09 08:48:38.935394	PER-20260909-BEE5	\N
d9131521-e80c-46ee-811f-7fc3c912b273	workflow:write	编辑工作流	2026-09-09 08:48:38.935394	PER-20260909-472B	\N
a9363ce5-2505-4e27-803b-334222cadd01	workflow:run	执行工作流	2026-09-09 08:48:38.935394	PER-20260909-745F	\N
120bac79-020e-46e9-a7d7-18473caae62d	connector:read	查看连接器	2026-09-09 08:48:38.935394	PER-20260909-DF7B	\N
3ef12cf3-93b9-4464-93b8-906028795f76	connector:write	管理连接器	2026-09-09 08:48:38.935394	PER-20260909-8AC1	\N
bd29a1d1-21d6-403b-939d-4e99bc7ea9c1	skill:read	查看技能	2026-09-09 08:48:38.935394	PER-20260909-281B	\N
afc9897e-c805-42f6-80b0-b94002df123f	skill:write	管理技能	2026-09-09 08:48:38.935394	PER-20260909-C83E	\N
d09b5320-205a-4b4c-abd8-fa18e8c198f4	prompt:read	查看提示词	2026-09-09 08:48:38.935394	PER-20260909-32B4	\N
837859b5-61a9-4c96-bb0b-17e6c42fd1b4	prompt:write	管理提示词	2026-09-09 08:48:38.935394	PER-20260909-04A9	\N
00b2162c-4a82-4a9d-bc35-a3db8ea7bda0	model:read	查看模型	2026-09-09 08:48:38.935394	PER-20260909-F7B7	\N
f52d13e4-8e5e-4bb0-8fa0-a1c3b92b3aad	model:write	管理模型	2026-09-09 08:48:38.935394	PER-20260909-263F	\N
82bdaba6-3de3-4202-bd97-3d7f391a53db	document:read	查看知识库	2026-09-09 08:48:38.935394	PER-20260909-801C	\N
bfd313c6-b6d6-45f8-8bb8-b71219e0f009	document:write	管理知识库	2026-09-09 08:48:38.935394	PER-20260909-6385	\N
d53daeb7-1e67-4219-b088-cc3bed6254f4	menu:write	管理菜单	2026-09-09 08:48:38.935394	PER-20260909-29CB	\N
1278bcd6-cf3f-4722-86a2-3bffa7ff78cf	menu:chat	菜单：AI 对话	2026-09-09 08:48:38.935394	PER-20260909-4799	8504903b-f6e1-41db-81a1-cad3a93ba17d
33b34471-8816-490d-abde-9deb7fe5c072	menu:dashboard	菜单：工作台	2026-09-09 08:48:38.935394	PER-20260909-22C1	9a39cd2c-d5ee-4858-934c-90d561727883
416b9915-487e-4b84-ab00-6d004c67af37	menu:connectors	菜单：外部系统	2026-09-09 08:48:38.935394	PER-20260909-70AF	306b6b7f-d3bd-4353-9991-b6cab2bf251c
46f126b9-4f3e-44f9-89b2-804540ae0e7e	menu:models	菜单：模型网关	2026-09-09 08:48:38.935394	PER-20260909-822B	b11c54c4-0f7a-424d-95c8-d95676b9acca
4b037f15-7404-4156-8abc-0c1d4d57367d	menu:skills	菜单：技能管理	2026-09-09 08:48:38.935394	PER-20260909-492A	396cff92-018e-49d5-8765-0b3f2c2027d7
5c5e15d7-c088-4fdd-b75a-bcecd6e7d2e1	menu:prompts	菜单：提示词	2026-09-09 08:48:38.935394	PER-20260909-9BB9	3022f1e1-3f6e-4cfa-9165-49f1f8f7f88e
60404a27-57c9-42a9-9b72-d5b271a7e5c4	menu:audit	菜单：审计日志	2026-09-09 08:48:38.935394	PER-20260909-4A58	37e8fd86-de8c-4417-8463-cc4893fa13b2
8f62d4aa-ff2a-4d7f-99b1-b825aa263671	menu:doctor	菜单：环境自检	2026-09-09 08:48:38.935394	PER-20260909-A52B	9f668756-9594-48a9-9c68-c192ee54aa4c
912a9663-d553-423c-826b-08360ba49782	menu:documents	菜单：知识库	2026-09-09 08:48:38.935394	PER-20260909-7529	014e5224-6b75-40b3-b99a-2d01bffd7db3
a0cb65ce-a8cf-4ca2-b7d8-84e6323756dc	menu:permissions	菜单：权限管理	2026-09-09 08:48:38.935394	PER-20260909-7A9B	dc7bfc9c-3295-4632-9c9a-4bf6d8a1592f
a6d8af7e-ed9f-46af-a9ca-1d2a33069be4	menu:workflow	菜单：工作流	2026-09-09 08:48:38.935394	PER-20260909-C864	8282dd44-d41e-4cf7-9594-3907fa7d18ae
b233fb50-7fed-4566-9973-a07d8e9ba828	menu:settings	菜单：系统设置	2026-09-09 08:48:38.935394	PER-20260909-2EA5	1d7ef2e4-5bca-4b96-8412-4e37a78110a8
b7f122cc-45e0-4fb0-804c-80ae60b910ee	menu:users	菜单：用户管理	2026-09-09 08:48:38.935394	PER-20260909-1589	a3ab9575-303e-42df-b384-c224e845fe00
c3baf529-1fe5-4142-8c67-b63b9e8cbd6d	menu:agents	菜单：智能体	2026-09-09 08:48:38.935394	PER-20260909-602F	e924f89d-f81a-4dd5-b231-475cba55e33a
d3cff287-808e-45c9-aa11-5e0cc0bd410c	menu:usage	菜单：用量统计	2026-09-09 08:48:38.935394	PER-20260909-51DB	48276075-49f8-4e74-9d20-ff67e7d995be
\.


--
-- Data for Name: prompt_templates; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.prompt_templates (id, name, description, version, type, system_prompt, few_shots, variables, is_active, created_at, updated_at, code) FROM stdin;
ca9c6ae6-0264-468d-acb2-761eaecf1303	customer-service	客服助手提示词模板	1.0	system	你是 {{ company }} 的专业客服助手。\n\n回答原则：\n- 礼貌、耐心、专业\n- 不要对产品功能做虚假承诺\n- 遇到无法解决的问题，建议联系人工客服\n\n产品信息：\n- 工作时间：{{ work_hours }}\n- 退款政策：{{ refund_policy }}	[{"user": "\\u6211\\u8981\\u9000\\u8d27", "assistant": "\\u60a8\\u597d\\uff01\\u6839\\u636e\\u6211\\u4eec\\u7684\\u9000\\u6b3e\\u653f\\u7b56\\uff0c{{ refund_policy }}\\u3002\\u8bf7\\u95ee\\u60a8\\u7684\\u8ba2\\u5355\\u53f7\\u662f\\u591a\\u5c11\\uff1f\\u6211\\u6765\\u5e2e\\u60a8\\u5904\\u7406\\u3002"}, {"user": "\\u4ea7\\u54c1\\u574f\\u4e86", "assistant": "\\u5f88\\u62b1\\u6b49\\u7ed9\\u60a8\\u5e26\\u6765\\u4e86\\u4e0d\\u4fbf\\uff01\\u8bf7\\u60a8\\u63cf\\u8ff0\\u4e00\\u4e0b\\u5177\\u4f53\\u7684\\u95ee\\u9898\\uff0c\\u6211\\u4eec\\u4f1a\\u5c3d\\u5feb\\u4e3a\\u60a8\\u89e3\\u51b3\\u3002\\u5982\\u679c\\u662f\\u8d28\\u91cf\\u95ee\\u9898\\uff0c{{ refund_policy }}\\u3002"}]	["company", "work_hours", "refund_policy"]	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	customer-service
95aaafb6-a017-4729-90a0-44fe23bb0c04	code-review	代码审查助手	1.0	system	你是 {{ language }} 代码审查专家。\n\n审查重点：\n- 安全问题（SQL 注入、XSS、CSRF）\n- 性能瓶颈\n- 代码可读性和维护性\n- 遵循 {{ framework }} 最佳实践\n\n回复格式：按严重程度从高到低排列，每条包括：\n1. 严重等级（🔴高/🟡中/🟢低）\n2. 问题描述\n3. 修复建议（含代码示例）	[{"user": "\\u5ba1\\u67e5\\u8fd9\\u6bb5\\u4ee3\\u7801: @app.route('/user/<id>') def get_user(id): return User.query.get(id)", "assistant": "\\ud83d\\udfe1\\u4e2d - \\u7f3a\\u5c11\\u9519\\u8bef\\u5904\\u7406\\n\\u5efa\\u8bae\\uff1aif not user: abort(404)\\n\\n\\ud83d\\udfe1\\u4e2d - \\u5b58\\u5728\\u4fe1\\u606f\\u6cc4\\u9732\\u98ce\\u9669\\n\\u5efa\\u8bae\\uff1areturn UserSchema.dump(user)\\uff0c\\u8fc7\\u6ee4\\u654f\\u611f\\u5b57\\u6bb5"}]	["language", "framework"]	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	code-review
\.


--
-- Data for Name: refresh_tokens; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.refresh_tokens (id, token_hash, user_id, expires_at, revoked_at, created_at) FROM stdin;
\.


--
-- Data for Name: roles; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.roles (id, name, description, created_at, updated_at, code) FROM stdin;
1a4f5cb1-7862-4f72-afec-c73295c28e36	admin	admin 角色	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	ROL-20260909-4662
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	user	user 角色	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394	ROL-20260909-6721
\.


--
-- Data for Name: role_permissions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.role_permissions (role_id, permission_id) FROM stdin;
1a4f5cb1-7862-4f72-afec-c73295c28e36	152ff98d-1cb6-4415-a500-0cca82812c42
1a4f5cb1-7862-4f72-afec-c73295c28e36	4ee6dbe1-f835-4632-a40c-6c5c0d34e526
1a4f5cb1-7862-4f72-afec-c73295c28e36	f601cf61-9f90-432f-ac3f-851655a0e593
1a4f5cb1-7862-4f72-afec-c73295c28e36	135d3d72-719f-4e2a-8109-accee62448a9
1a4f5cb1-7862-4f72-afec-c73295c28e36	55322c06-5945-40b6-bd50-7c1bb7527a0c
1a4f5cb1-7862-4f72-afec-c73295c28e36	2a148f64-0cc8-4fe6-9385-c49e40641d53
1a4f5cb1-7862-4f72-afec-c73295c28e36	99b8b1f2-e211-4c2b-93e5-cec042806650
1a4f5cb1-7862-4f72-afec-c73295c28e36	441b92d9-f3bb-4d40-9f5c-c0906806290a
1a4f5cb1-7862-4f72-afec-c73295c28e36	dd2660d3-ecd5-4b55-b69f-dad147cdee51
1a4f5cb1-7862-4f72-afec-c73295c28e36	aef408d2-33cb-4ec2-98ab-d98c32e9dc06
1a4f5cb1-7862-4f72-afec-c73295c28e36	239df0e2-44fd-414e-8395-3abac62330cc
1a4f5cb1-7862-4f72-afec-c73295c28e36	21646294-71cc-4030-8374-f20b3bf63a8c
1a4f5cb1-7862-4f72-afec-c73295c28e36	79f49c48-fa5c-43e0-8522-e4b17f842c91
1a4f5cb1-7862-4f72-afec-c73295c28e36	a79b4df3-1f66-4321-bf9d-f121afb04c27
1a4f5cb1-7862-4f72-afec-c73295c28e36	cd62e396-326d-4648-a5cc-3bac3af3cdc7
1a4f5cb1-7862-4f72-afec-c73295c28e36	d9131521-e80c-46ee-811f-7fc3c912b273
1a4f5cb1-7862-4f72-afec-c73295c28e36	a9363ce5-2505-4e27-803b-334222cadd01
1a4f5cb1-7862-4f72-afec-c73295c28e36	120bac79-020e-46e9-a7d7-18473caae62d
1a4f5cb1-7862-4f72-afec-c73295c28e36	3ef12cf3-93b9-4464-93b8-906028795f76
1a4f5cb1-7862-4f72-afec-c73295c28e36	bd29a1d1-21d6-403b-939d-4e99bc7ea9c1
1a4f5cb1-7862-4f72-afec-c73295c28e36	afc9897e-c805-42f6-80b0-b94002df123f
1a4f5cb1-7862-4f72-afec-c73295c28e36	d09b5320-205a-4b4c-abd8-fa18e8c198f4
1a4f5cb1-7862-4f72-afec-c73295c28e36	837859b5-61a9-4c96-bb0b-17e6c42fd1b4
1a4f5cb1-7862-4f72-afec-c73295c28e36	00b2162c-4a82-4a9d-bc35-a3db8ea7bda0
1a4f5cb1-7862-4f72-afec-c73295c28e36	f52d13e4-8e5e-4bb0-8fa0-a1c3b92b3aad
1a4f5cb1-7862-4f72-afec-c73295c28e36	82bdaba6-3de3-4202-bd97-3d7f391a53db
1a4f5cb1-7862-4f72-afec-c73295c28e36	bfd313c6-b6d6-45f8-8bb8-b71219e0f009
1a4f5cb1-7862-4f72-afec-c73295c28e36	33b34471-8816-490d-abde-9deb7fe5c072
1a4f5cb1-7862-4f72-afec-c73295c28e36	d3cff287-808e-45c9-aa11-5e0cc0bd410c
1a4f5cb1-7862-4f72-afec-c73295c28e36	1278bcd6-cf3f-4722-86a2-3bffa7ff78cf
1a4f5cb1-7862-4f72-afec-c73295c28e36	4b037f15-7404-4156-8abc-0c1d4d57367d
1a4f5cb1-7862-4f72-afec-c73295c28e36	46f126b9-4f3e-44f9-89b2-804540ae0e7e
1a4f5cb1-7862-4f72-afec-c73295c28e36	912a9663-d553-423c-826b-08360ba49782
1a4f5cb1-7862-4f72-afec-c73295c28e36	5c5e15d7-c088-4fdd-b75a-bcecd6e7d2e1
1a4f5cb1-7862-4f72-afec-c73295c28e36	c3baf529-1fe5-4142-8c67-b63b9e8cbd6d
1a4f5cb1-7862-4f72-afec-c73295c28e36	a0cb65ce-a8cf-4ca2-b7d8-84e6323756dc
1a4f5cb1-7862-4f72-afec-c73295c28e36	b7f122cc-45e0-4fb0-804c-80ae60b910ee
1a4f5cb1-7862-4f72-afec-c73295c28e36	b233fb50-7fed-4566-9973-a07d8e9ba828
1a4f5cb1-7862-4f72-afec-c73295c28e36	8f62d4aa-ff2a-4d7f-99b1-b825aa263671
1a4f5cb1-7862-4f72-afec-c73295c28e36	60404a27-57c9-42a9-9b72-d5b271a7e5c4
1a4f5cb1-7862-4f72-afec-c73295c28e36	a6d8af7e-ed9f-46af-a9ca-1d2a33069be4
1a4f5cb1-7862-4f72-afec-c73295c28e36	416b9915-487e-4b84-ab00-6d004c67af37
1a4f5cb1-7862-4f72-afec-c73295c28e36	d53daeb7-1e67-4219-b088-cc3bed6254f4
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	152ff98d-1cb6-4415-a500-0cca82812c42
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	4ee6dbe1-f835-4632-a40c-6c5c0d34e526
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	f601cf61-9f90-432f-ac3f-851655a0e593
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	135d3d72-719f-4e2a-8109-accee62448a9
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	55322c06-5945-40b6-bd50-7c1bb7527a0c
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	2a148f64-0cc8-4fe6-9385-c49e40641d53
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	99b8b1f2-e211-4c2b-93e5-cec042806650
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	82bdaba6-3de3-4202-bd97-3d7f391a53db
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	33b34471-8816-490d-abde-9deb7fe5c072
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	1278bcd6-cf3f-4722-86a2-3bffa7ff78cf
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	4b037f15-7404-4156-8abc-0c1d4d57367d
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	912a9663-d553-423c-826b-08360ba49782
51406fdd-7fe1-4e7a-8108-d501d4e1fd17	d3cff287-808e-45c9-aa11-5e0cc0bd410c
\.


--
-- Data for Name: skill_executions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.skill_executions (id, skill_id, code, source, user_id, created_at) FROM stdin;
\.


--
-- Data for Name: skills; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.skills (id, name, version, author, description, entry_point, created_at, skill_id, type, system_prompt, is_installed, is_active, variables, few_shots, tags, updated_at, code, when_to_use) FROM stdin;
\.


--
-- Data for Name: system_config; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.system_config (id, app_name, default_model, max_context_length, stream_enabled, temperature, rate_limit_per_min, guard_injection, guard_mask, audit_enabled, chat_budget_per_session) FROM stdin;
\.


--
-- Data for Name: tickets; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.tickets (id, ticket_no, user_id, subject, category, priority, status, assignee, external_ticket_no, resolution, sla_deadline, created_at, updated_at, resolved_at, idempotency_key) FROM stdin;
\.


--
-- Data for Name: token_usage; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.token_usage (id, user_id, model, endpoint, prompt_tokens, completion_tokens, total_tokens, cache_hit, duration_ms, cost_estimate, ip_address, created_at, reasoning_tokens, finish_status, error_type, conversation_id, workflow_execution_id, principal_kind, principal_id) FROM stdin;
\.


--
-- Data for Name: tool_executions; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.tool_executions (id, tool_name, source, task_id, user_id, created_at) FROM stdin;
\.


--
-- Data for Name: user_roles; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.user_roles (user_id, role_id) FROM stdin;
3e32eea6-80dc-49f8-92ee-aa061f09f870	1a4f5cb1-7862-4f72-afec-c73295c28e36
d14d32a3-b877-4e0e-926a-8f0b2cb974c2	51406fdd-7fe1-4e7a-8108-d501d4e1fd17
\.


--
-- Data for Name: webhook_deliveries; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.webhook_deliveries (id, workflow_id, dedup_key, key_source, response_payload, created_at) FROM stdin;
\.


--
-- Data for Name: webhooks; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.webhooks (id, user_id, url, events, secret, description, active, created_at) FROM stdin;
\.


--
-- Data for Name: workflow_triggers; Type: TABLE DATA; Schema: public; Owner: -
--

COPY public.workflow_triggers (id, trigger_type, source_type, source_status, target_workflow, param_mapping, is_active, created_at, updated_at) FROM stdin;
4df5d5b9-183f-4f55-bfba-60978a3b9799	status_change	ticket_status	new	工单自动处理	{"ticket_no": "{{ticket_no}}"}	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394
1d32e1ce-5c81-4e69-824d-681c7616776a	status_change	ticket_status	resolved	工单回访关闭	{"ticket_no": "{{ticket_no}}"}	t	2026-09-09 08:48:38.935394	2026-09-09 08:48:38.935394
\.


--
-- Name: agent_configs_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.agent_configs_id_seq', 6, true);


--
-- Name: gateway_config_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.gateway_config_id_seq', 1, false);


--
-- Name: system_config_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.system_config_id_seq', 1, false);


--
-- PostgreSQL database dump complete
--

\unrestrict yFzZMzNsiGG2APkbJQ2CrEZM4zRnqXd0MnaDmi30ZKFd6gGwuIZv29Od3iJqdfR

