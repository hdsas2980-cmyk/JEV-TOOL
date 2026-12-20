// Only fixed messages cross the Python/Electron boundary. Never echo raw stderr/error.
const messages={
 identity_key_unavailable:'当前 Windows 账户无法解开认证密钥。请使用原账户，或在「系统设置 → 账户与密码重置」设置新密码，再启动服务。',
 identity_file_invalid:'认证文件格式无效或不可读。请检查 data/.auth/identity.json 权限或从本机备份恢复。未覆盖原文件。',
 service_must_stop:'服务正在运行，修改监听地址或端口前必须先停止服务。当前配置未改变。',
 instance_occupied:'数据目录被其他实例占用，请先停止并退出旧 JEV；不会强制关闭未知进程。',
 settings_changed:'配置已被其他操作修改，请重新读取后再保存。',
 development_loopback_only:'开发模式只能本机访问。启用局域网访问请将部署模式改为生产。',
 port_assigned:'端口已分配给另一个运行配置，请选择其他端口。',
 settings_invalid:'配置未通过校验，请核对监听地址、端口（1024–65535）、部署模式和连接参数。',
 config_identity:'jev.env 含程序路径或安装身份覆盖项，不能沿用。请核对配置文件。',
 config_duplicate:'jev.env 存在重复配置项，请先合并重复项再核对。',
};
export function operationError(response){return new Error(Object.hasOwn(messages,response?.error_code)?messages[response.error_code]:'操作未完成，请核对配置、权限和当前服务状态。');}
