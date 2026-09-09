import type { MessageInstance } from 'antd/es/message/interface';
import type { ModalStaticFunctions } from 'antd/es/modal/confirm';

export interface DeleteConfirmOptions {
  noun: string;
  title?: string;
  content?: string;
  okText?: string;
  successMsg?: string;
  onOk: () => Promise<void> | void;
}

/** 统一"确认删除"弹窗。onOk 内须由调用方自行加载列表；成功/失败提示由本函数统一处理。 */
export function confirmDelete(
  modal: Pick<ModalStaticFunctions, 'confirm'>,
  opts: DeleteConfirmOptions,
  messageApi: MessageInstance,
) {
  modal.confirm({
    title: opts.title ?? '确认删除',
    content: opts.content ?? `确定要删除${opts.noun}吗？此操作不可撤销。`,
    okText: opts.okText ?? '删除',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      try {
        await opts.onOk();
        messageApi.success(opts.successMsg ?? '已删除');
      } catch {
        messageApi.error('删除失败');
      }
    },
  });
}
