/**
 * 环境自检页数据层 —— GET /api/v1/settings/doctor（仅管理员）。
 * 契约与后端 doctor_report 响应一致：healthy + 有序 checks + backend_dir + generated_at。
 */
import { request } from '@umijs/max';

export interface DoctorCheck {
  /** 检查分组（依赖 / 配置 / 网络 / 数据库） */
  group: string;
  name: string;
  ok: boolean;
  detail: string;
}

export interface DoctorReport {
  /** 无任何失败项时为 true */
  healthy: boolean;
  checks: DoctorCheck[];
  /** 后端工作目录（alembic.ini / DB 所在） */
  backend_dir: string;
  /** 生成时刻（UTC ISO，如 2026-09-06T08:00:00Z） */
  generated_at: string;
}

/** 拉取后端环境自检报告。 */
export async function fetchDoctorReport(): Promise<DoctorReport> {
  return request('/api/v1/settings/doctor');
}
