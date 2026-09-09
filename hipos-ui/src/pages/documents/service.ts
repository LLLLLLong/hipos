import { request } from '@umijs/max';
import { triggerDownload } from '@/utils/format';

export interface CollectionItem {
  id: string;
  name: string;
  description: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  doc_count?: number;
}

export interface DocumentItem {
  id: string;
  code: string;
  filename: string;
  file_type: string;
  file_size: number;
  status: string;
  error_message?: string;
  collection_id?: string;
  chunk_size?: number;
  chunk_overlap?: number;
  chunks_total?: number;
  chunks_indexed?: number;
  created_at: string;
  updated_at: string;
  content?: string;
}

export interface DocumentStats {
  total: number;
  indexed: number;
  total_size_bytes: number;
  total_size_label: string;
  by_type: Array<{ type: string; count: number }>;
}

const API = '/api/v1/documents';

/**
 * Fetch a paginated, filterable list of uploaded documents.
 * @param params - Optional search/filter/pagination parameters
 * @param params.search - Keyword search on filename
 * @param params.page - Page number (1-based)
 * @param params.page_size - Items per page
 * @param params.file_type - Filter by file extension/type
 * @param params.collection_id - Filter by collection id
 * @param params.sortBy - Sort column name
 * @param params.sortOrder - Sort direction ('asc' | 'desc')
 * @returns Paginated document list with total and total_pages
 */
export async function fetchDocs(params?: {
  search?: string;
  page?: number;
  page_size?: number;
  file_type?: string;
  collection_id?: string;
  sortBy?: string;
  sortOrder?: string;
}): Promise<{
  items: DocumentItem[];
  total: number;
  page: number;
  total_pages: number;
}> {
  const queryParams: Record<string, string | number> = {};
  if (params?.search) queryParams.keyword = params.search;
  if (params?.page) queryParams.page = params.page;
  if (params?.page_size) queryParams.page_size = params.page_size;
  if (params?.file_type) queryParams.file_type = params.file_type;
  if (params?.collection_id) queryParams.collection_id = params.collection_id;
  if (params?.sortBy) queryParams.sortBy = params.sortBy;
  if (params?.sortOrder) queryParams.sortOrder = params.sortOrder;
  return request(API, { params: queryParams });
}

/**
 * Fetch details for a single document by its ID.
 * @param id - The document ID
 * @returns Document detail including optional content field
 */
export async function fetchDocDetail(id: string): Promise<DocumentItem> {
  return request(`${API}/${id}`);
}

/**
 * Trigger re-indexing of a document for RAG/search.
 * @param id - The document ID
 * @returns Full document object (status=processing, progress read via fetchDocDetail)
 */
export async function reindexDoc(id: string): Promise<DocumentItem> {
  return request(`${API}/${id}/reindex`, { method: 'POST' });
}

export interface ChunkItem {
  index: number;
  text: string;
  char_count: number;
}

export interface ChunkPreviewResponse {
  total: number;
  chunk_size?: number;
  chunk_overlap?: number;
  chunks: ChunkItem[];
}

/**
 * Fetch the RAG chunk preview for a document — how the extracted text is split into chunks.
 * @param id - The document ID
 * @returns Total chunk count and each chunk's preview text + char count
 */
export async function fetchDocChunks(
  id: string,
): Promise<ChunkPreviewResponse> {
  return request(`${API}/${id}/chunks`);
}

/** 从后端错误响应中提取 detail 文案（FastAPI 400 格式）。 */
function extractDetail(responseText: string): string {
  try {
    const data = JSON.parse(responseText) as { detail?: string };
    return data.detail || '';
  } catch {
    return '';
  }
}

/**
 * 分块预览（纯计算不落库）：对本地文件按给定切块参数实时计算分块，返回每块前 500 字符。
 * 用原生 XHR 手动带 Authorization 头（同 downloadDoc）——request 配置未注入 Bearer，
 * 且项目内 multipart 上传均走原生 XHR/fetch，保持一致便于错误处理。
 * @param file - 待预览的本地文件
 * @param chunkSize - 切块大小（字符）
 * @param chunkOverlap - 重叠大小（字符）
 */
export async function previewChunks(
  file: File,
  chunkSize: number,
  chunkOverlap: number,
): Promise<ChunkPreviewResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API}/preview-chunks`);
    const token = localStorage.getItem('hipos-token') || '';
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
    xhr.addEventListener('load', () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as ChunkPreviewResponse);
        } catch {
          reject(new Error('预览响应解析失败'));
        }
        return;
      }
      reject(new Error(extractDetail(xhr.responseText) || '分块预览失败'));
    });
    xhr.addEventListener('error', () =>
      reject(new Error('网络错误，分块预览失败')),
    );
    const form = new FormData();
    form.append('file', file);
    form.append('chunk_size', String(chunkSize));
    form.append('chunk_overlap', String(chunkOverlap));
    xhr.send(form);
  });
}

/**
 * Update a document's chunk parameters and trigger async re-indexing.
 * @param id - The document ID
 * @param data - New chunk params (all optional)
 */
export async function updateDoc(
  id: string,
  data: { chunk_size?: number; chunk_overlap?: number },
): Promise<DocumentItem> {
  return request(`${API}/${id}`, { method: 'PUT', data });
}

/**
 * Delete a single document.
 * @param id - The document ID
 */
export async function deleteDoc(id: string): Promise<void> {
  return request(`${API}/${id}`, { method: 'DELETE' });
}

/**
 * Fetch aggregate statistics for all documents (totals, indexed count, size by type).
 * @returns Document statistics including totals, size, and breakdown by file type
 */
export async function fetchDocStats(): Promise<DocumentStats> {
  return request(`${API}/stats`);
}

/**
 * Download a document file blob and trigger browser download.
 * Uses native fetch to include Authorization header for blob download.
 * @param id - The document ID
 * @param filename - Suggested filename for the download
 */
export async function downloadDoc(id: string, filename: string): Promise<void> {
  const token = localStorage.getItem('hipos-token') || '';
  const resp = await fetch(`${API}/${id}/download`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  const blob = await resp.blob();
  triggerDownload(blob, filename);
}

export interface RagSearchResult {
  content: string;
  source: string;
  score: number;
  chunk_index: number;
  doc_id?: string;
}

export interface RagSearchResponse {
  query: string;
  results: RagSearchResult[];
  total: number;
}

/**
 * Hybrid RAG retrieval — search the knowledge base for the most relevant chunks.
 * @param query - The natural-language question to search with
 * @param topK - Number of results to return (backend enforces 1–20)
 * @param collectionId - Optional collection id to limit the search scope
 * @returns Matched chunks with source document, content, and similarity score
 */
export async function searchRag(
  query: string,
  topK = 5,
  collectionId?: string,
): Promise<RagSearchResponse> {
  return request('/api/v1/rag/search', {
    method: 'POST',
    data: { query, top_k: topK, collection_id: collectionId || undefined },
  });
}

// ── 知识库集合（分组） ────────────────────────────────

const COLLECTIONS_API = '/api/v1/collections';

/**
 * Fetch all knowledge base collections.
 * @returns Collections list with total count
 */
export async function fetchCollections(): Promise<{
  items: CollectionItem[];
  total: number;
}> {
  return request(COLLECTIONS_API);
}

/**
 * Create a new collection.
 * @param data - Collection name (required) and description
 */
export async function createCollection(data: {
  name: string;
  description?: string;
}): Promise<CollectionItem> {
  return request(COLLECTIONS_API, { method: 'POST', data });
}

/** 检索访问边界：集合对外部凭证（API Key / Agent SA）的检索授权。 */
export interface CollectionAccessItem {
  principal_kind: 'api_key' | 'agent_sa';
  principal_id: string;
}

export interface CollectionAccessResponse {
  items: CollectionAccessItem[];
  total: number;
}

/** 授权候选主体（当前用户自己可检索该集合的 API Key / Agent SA）。 */
export interface AccessPrincipal {
  kind: 'api_key' | 'agent_sa';
  id: string;
  name: string;
  is_active: boolean;
}

/**
 * Fetch a collection's currently authorized principals (for pre-filling the grant UI).
 * @param collectionId - The collection ID
 */
export async function fetchCollectionAccess(
  collectionId: string,
): Promise<CollectionAccessResponse> {
  return request(`${COLLECTIONS_API}/${collectionId}/access`);
}

/**
 * Replace the authorized principals of a collection (idempotent overwrite).
 * @param collectionId - The collection ID
 * @param items - New full grant set
 */
export async function updateCollectionAccess(
  collectionId: string,
  items: CollectionAccessItem[],
): Promise<CollectionAccessResponse> {
  return request(`${COLLECTIONS_API}/${collectionId}/access`, {
    method: 'PUT',
    data: { items },
  });
}

/**
 * Fetch the current user's API Keys and Agent Service Accounts as grant candidates.
 */
export async function fetchAccessPrincipals(): Promise<AccessPrincipal[]> {
  const [keys, accounts] = await Promise.all([
    request<Array<{ id: string; name: string; is_active: boolean }>>(
      '/api/v1/api-keys',
    ),
    request<Array<{ id: string; name: string; is_active: boolean }>>(
      '/api/v1/service-accounts',
    ),
  ]);
  return [
    ...keys.map((k) => ({ kind: 'api_key' as const, ...k })),
    ...accounts.map((a) => ({ kind: 'agent_sa' as const, ...a })),
  ];
}
