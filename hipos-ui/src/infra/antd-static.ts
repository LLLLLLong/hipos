/**
 * antd v6 静态 API 持有者.
 * 解决 AntdHolder 挂载前调用 getMessage() 报错的问题：
 * fallback 始终返回真实的 antd 静态 message 实例。
 */
import { message, notification } from 'antd';
import type { MessageInstance } from 'antd/es/message/interface';
import type { NotificationInstance } from 'antd/es/notification/interface';

let _message: MessageInstance | null = null;
let _notification: NotificationInstance | null = null;

export function setMessageApi(api: MessageInstance) {
  _message = api;
}

export function setNotificationApi(api: NotificationInstance) {
  _notification = api;
}

export function getMessage(): MessageInstance {
  return _message || message;
}

export function getNotification(): NotificationInstance {
  return _notification || notification;
}
