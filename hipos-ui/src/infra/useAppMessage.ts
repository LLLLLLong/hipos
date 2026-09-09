import { App } from 'antd';
import type { ModalStaticFunctions } from 'antd/es/modal/confirm';

/** 使用 antd App 上下文的 message 和 modal 实例，消除静态 API warning */
export function useAppMessage() {
  const { message } = App.useApp();
  return message;
}

export function useAppModal(): Omit<ModalStaticFunctions, 'warn'> {
  const { modal } = App.useApp();
  return modal;
}
