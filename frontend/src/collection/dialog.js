import {createManagedDialog} from '../shared/managed-dialog.js';
export const dialogShell=(title,content)=>createManagedDialog({title,content,className:'collection-dialog'});
