import '../../src/styles.css';
import '../../src/collection/styles.css';
import {openDatabaseResource} from '../../src/collection/database-editor.js';
document.querySelector('#open').onclick=()=>openDatabaseResource({resources:{revision:0}},null,()=>{});
