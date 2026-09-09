import { Select as AntdSelect, ConfigProvider } from 'antd';
import { createStyles } from 'antd-style';
import type {
  ChangeEvent,
  CSSProperties,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from 'react';
import { Children, isValidElement } from 'react';
import { ColorTokens, FONT_FAMILY, FormTokens } from '@/styles/form-tokens';

/**
 * antd Select 主题微调 —— 与全局表单正典（40px 高 / 10px 圆角 / 浅灰边框）
 * 对齐；option 悬停行用淡蓝（原生 <select> 弹层无法着色，改由真实 DOM 渲染）。
 * controlItemBgActiveHover =「已选中 + 被悬停」重合态背景，实底主题蓝；
 * 白字由 styles.selectPopup 后代规则补齐（背景 token 只管底色，文字需另行覆盖）。
 */
const SELECT_THEME = {
  token: {
    controlHeight: 40,
    borderRadius: 10,
    fontSize: 14,
    colorBorder: ColorTokens.surfaceBorder,
    colorPrimary: ColorTokens.brandPrimary,
    // 选中+悬停重合态：比主蓝淡一档的实底蓝（#3b82e0），既明显区别于普通悬停
    // 淡蓝 #dbe8ff，又保证白字/白勾对比度充足（≈5:1）
    controlItemBgActiveHover: '#3b82e0',
  },
  components: {
    Select: {
      optionActiveBg: '#dbe8ff', // 悬停高亮：品牌蓝 12% 于白
      optionSelectedBg: '#dbe8ff',
      optionSelectedColor: ColorTokens.brandPrimary,
      optionSelectedFontWeight: 600,
      optionFontSize: 14,
      // 呼吸感：行上下留白加大，文字不再贴紧行缘
      optionPadding: '9px 16px',
      selectorBg: ColorTokens.surfaceCard,
      hoverBorderColor: '#93b6ea', // 与原表单 hover 边框一致（品牌蓝 40% 混浅灰）
      activeBorderColor: ColorTokens.brandPrimary,
    },
  },
} as const;

/**
 * 弹窗表单字段公共组件 —— 统一 7 个列表页弹窗表单的 label + 控件样式正典。
 * 正典：label 13px/600/mb10；input/select/textarea 共享 40px 高、10px 圆角、
 * focus 3px/18% 阴影。背景用 var(--db-card) 与弹窗面板一致。
 */
export interface FormFieldProps {
  label: ReactNode;
  /** 必填：label 文字后渲染红色星号（与既有页面写法一致） */
  required?: boolean;
  children: ReactNode;
  /** 字段组外层间距（个别页需要，如 flex 布局下的 flex:1 / 宽度） */
  style?: CSSProperties;
}

/** 单行文本输入框：默认 type="text"，可用 props.type 覆盖（password/email/number） */
export interface TextInputProps extends InputHTMLAttributes<HTMLInputElement> {
  /** 等宽字体（代码/配置类输入） */
  mono?: boolean;
}

/** 多行文本域：高度由 rows 控制，min-height 70px，可纵向拖拽 */
export interface TextAreaProps
  extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  mono?: boolean;
}

/**
 * 下拉选择框：children 传 <option>，内部由 antd Select 渲染（option 悬停淡蓝）。
 * 对调用方保持原生 <select> 语义：value 原样传入、onChange 收到 {target:{value}}，
 * 值统一按字符串处理（与原生 select 行为一致）。
 */
export interface SelectInputProps
  extends SelectHTMLAttributes<HTMLSelectElement> {
  /** 无选中值时的占位文案（原生 <select> 无此属性，透传给 antd Select） */
  placeholder?: string;
}

const useFieldStyles = createStyles(({ css }) => ({
  label: css`
    display: block;
    font-size: 13px;
    font-weight: 600;
    color: var(--db-fg);
    margin-bottom: 10px;
    line-height: 1;
  `,
  input: css`
    width: 100%;
    height: 40px;
    border: 1px solid var(--db-border);
    border-radius: ${FormTokens.inputRadius};
    padding: 0 14px;
    font: 14px ${FONT_FAMILY};
    color: var(--db-fg);
    background: var(--db-card);
    outline: none;
    box-sizing: border-box;
    transition: border-color 0.16s, box-shadow 0.16s;
    &:hover:not(:focus):not(:disabled) {
      border-color: color-mix(in srgb, var(--db-primary) 40%, var(--db-border));
    }
    &:focus {
      border-color: var(--db-primary);
      box-shadow: 0 0 0 3px color-mix(in srgb, var(--db-primary) 18%, transparent);
    }
    &::placeholder {
      color: var(--db-muted-fg);
    }
  `,
  textarea: css`
    width: 100%;
    min-height: 90px;
    border: 1px solid var(--db-border);
    border-radius: ${FormTokens.inputRadius};
    padding: 10px 14px;
    font: 14px ${FONT_FAMILY};
    color: var(--db-fg);
    background: var(--db-card);
    outline: none;
    box-sizing: border-box;
    resize: vertical;
    line-height: 1.5;
    transition: border-color 0.16s, box-shadow 0.16s;
    &:hover:not(:focus):not(:disabled) {
      border-color: color-mix(in srgb, var(--db-primary) 40%, var(--db-border));
    }
    &:focus {
      border-color: var(--db-primary);
      box-shadow: 0 0 0 3px color-mix(in srgb, var(--db-primary) 18%, transparent);
    }
    &::placeholder {
      color: var(--db-muted-fg);
    }
  `,
  mono: css`
    font-family: 'JetBrains Mono', monospace;
  `,
  selectPopup: css`
    /* 选中项被悬停（selected+active）＝实底主题蓝底，文字与勾标压白保证可读。
       & 即本类（挂在 popup 根上），后代选择器只命中本封装下拉，不污染其它 antd Select。 */
    & .ant-select-item-option-selected.ant-select-item-option-active {
      color: #fff;
      .ant-select-item-option-state {
        color: #fff;
      }
    }
  `,
}));

export function FormField({
  label,
  required,
  children,
  style,
}: FormFieldProps) {
  const { styles } = useFieldStyles();
  return (
    <div style={style}>
      {/* 通用 label 容器，与控件的关联由使用方通过 children 内的 input id 建立 */}
      {/* biome-ignore lint/a11y/noLabelWithoutControl: 字段 label 与控件关联由使用方提供 */}
      <label className={styles.label}>
        {label}
        {required && <span style={{ color: '#ef4444', marginLeft: 3 }}>*</span>}
      </label>
      {children}
    </div>
  );
}

export function TextInput({ mono, className, style, ...rest }: TextInputProps) {
  const { styles } = useFieldStyles();
  const cls = [styles.input, mono ? styles.mono : '', className]
    .filter(Boolean)
    .join(' ');
  return <input type="text" {...rest} className={cls} style={style} />;
}

export function TextArea({ mono, className, style, ...rest }: TextAreaProps) {
  const { styles } = useFieldStyles();
  const cls = [styles.textarea, mono ? styles.mono : '', className]
    .filter(Boolean)
    .join(' ');
  return <textarea {...rest} className={cls} style={style} />;
}

export function SelectInput({
  id,
  className,
  style,
  value,
  onChange,
  children,
  disabled,
  placeholder,
}: SelectInputProps) {
  const { styles } = useFieldStyles();
  // children <option> → antd options；value 统一字符串化，与原生 select 语义一致
  const options: { value: string; label: ReactNode; disabled?: boolean }[] = [];
  Children.forEach(children, (child) => {
    if (!isValidElement(child)) return;
    const opt = child.props as {
      value?: string | number;
      disabled?: boolean;
      children?: ReactNode;
    };
    if (opt.value === undefined) return;
    options.push({
      value: String(opt.value),
      label: opt.children,
      disabled: opt.disabled,
    });
  });
  const handleChange = (v: unknown) =>
    onChange?.({
      target: { value: String(v ?? '') },
    } as ChangeEvent<HTMLSelectElement>);
  return (
    <ConfigProvider theme={SELECT_THEME}>
      <AntdSelect
        id={id}
        className={className}
        classNames={{ popup: { root: styles.selectPopup } }}
        style={{ width: '100%', ...style }}
        value={value === undefined ? undefined : String(value)}
        options={options}
        onChange={handleChange}
        disabled={disabled}
        placeholder={placeholder}
      />
    </ConfigProvider>
  );
}

export default FormField;
