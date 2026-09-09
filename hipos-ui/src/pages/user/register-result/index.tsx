/**
 * 注册成功页 —— 仅展示注册成功结果，引导用户登录（无邮件激活流程）。
 * 路由: /user/register-result
 */
import { history, useModel, useSearchParams } from '@umijs/max';
import { Button, Result } from 'antd';
import { createStyles } from 'antd-style';
import React from 'react';

const useStyles = createStyles(({ css }) => ({
  page: css`
    min-height: 100vh;
    display: grid;
    place-items: center;
    background: #f5f6f8;
  `,
}));

const RegisterResult: React.FC = () => {
  const { styles } = useStyles();
  const { initialState } = useModel('@@initialState');
  const [params] = useSearchParams();
  const account = params.get('account');
  const title = account ? `账户「${account}」注册成功` : '注册成功';

  return (
    <div className={styles.page}>
      <Result
        status="success"
        title={title}
        subTitle={`你的账户已创建，请登录后开始使用 ${initialState?.appName ?? 'Hipos AI'}。`}
        extra={
          <Button type="primary" onClick={() => history.push('/user/login')}>
            立即登录
          </Button>
        }
      />
    </div>
  );
};

export default RegisterResult;
