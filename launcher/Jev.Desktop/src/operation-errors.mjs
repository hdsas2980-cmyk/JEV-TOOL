// Only fixed messages cross the Python/Electron boundary. Never echo raw stderr/error.
const messages={
 service_must_stop:'服务正在运行，修改监听地址或端口前必须先停止服务。当前配置未改变。',
 instance_occupied:'数据目录被其他实例占用，请先停止并退出旧 JEV；不会强制关闭未知进程。',
 settings_changed:'配置已被其他操作修改，请重新读取后再保存。',
 development_loopback_only:'开发模式只能本机访问。启用局域网访问请将部署模式改为生产。',
 port_assigned:'端口已分配给另一个运行配置，请选择其他端口。',
 settings_invalid:'配置校验未通过，请核对监听地址、端口、部署模式及各项输入范围。',
};
export function operationError(response){return new Error(Object.hasOwn(messages,response?.error_code)?messages[response.error_code]:'操作未完成，请核对配置、权限和当前服务状态。');}
