// Real Element Plus form primitives for incrementally migrated views.
// Keep imports/styles here rather than making each module maintain a new UI stack.
export {createApp, h, reactive, Teleport} from 'vue';
export {ElForm, ElFormItem} from 'element-plus/es/components/form/index.mjs';
export {ElInput} from 'element-plus/es/components/input/index.mjs';
export {ElButton} from 'element-plus/es/components/button/index.mjs';
import 'element-plus/es/components/form/style/css.mjs';
import 'element-plus/es/components/input/style/css.mjs';
import 'element-plus/es/components/button/style/css.mjs';
import '../element-theme.css';

export {ElSelect, ElOption} from 'element-plus/es/components/select/index.mjs';
import 'element-plus/es/components/select/style/css.mjs';
