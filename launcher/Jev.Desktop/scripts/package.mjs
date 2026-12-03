// Build the desktop component in an isolated output. Does not mutate installations or publish.
import {packager} from '@electron/packager';
import {flipFuses,getCurrentFuseWire,FuseVersion,FuseV1Options,FuseState} from '@electron/fuses';
import {listPackage} from '@electron/asar';
import {NtExecutable,NtExecutableResource} from 'resedit';
import {access,readFile,writeFile,readdir,stat} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join,resolve,dirname,isAbsolute} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
const source=fileURLToPath(new URL('..',import.meta.url));
if(![3,4].includes(process.argv.length)||!isAbsolute(process.argv[2]))throw Error('Provide one new absolute output directory.');
const output=resolve(process.argv[2]);
try{await access(output);throw Error('Output already exists; refusing to overwrite an artifact.');}catch(error){if(error.code!=='ENOENT')throw error;}
const pkg=JSON.parse(await readFile(join(source,'package.json'),'utf8'));
const productVersion=process.argv[3]||pkg.version;if(!/^\d+\.\d+\.\d+$/.test(productVersion))throw Error('Invalid product version.');
const checksums=JSON.parse(await readFile(join(source,'node_modules','electron','checksums.json'),'utf8'));
if(!/^[a-f0-9]{64}$/.test(checksums[`electron-v${pkg.devDependencies.electron}-win32-x64.zip`]||''))throw Error('Missing pinned Electron checksum.');
const [artifact]=await packager({dir:source,out:output,name:'JEV',executableName:'Jev.Launcher',platform:'win32',arch:'x64',electronVersion:pkg.devDependencies.electron,appVersion:productVersion,
 download:{checksums},asar:true,prune:true,overwrite:false,icon:join(source,'ui','jev.ico'),win32metadata:{CompanyName:'JEV',FileDescription:'JEV 本机控制台',ProductName:'JEV'},
 ignore:[/^\/(tests|scripts|node_modules)(\/|$)/,/^\/package-lock\.json$/],
});
const executable=join(artifact,'Jev.Launcher.exe'),asar=join(artifact,'resources','app.asar');
const fuses={version:FuseVersion.V1,[FuseV1Options.RunAsNode]:false,[FuseV1Options.EnableCookieEncryption]:true,[FuseV1Options.EnableNodeOptionsEnvironmentVariable]:false,[FuseV1Options.EnableNodeCliInspectArguments]:false,[FuseV1Options.EnableEmbeddedAsarIntegrityValidation]:true,[FuseV1Options.OnlyLoadAppFromAsar]:true,[FuseV1Options.GrantFileProtocolExtraPrivileges]:false};
await flipFuses(executable,fuses);const wire=await getCurrentFuseWire(executable);
for(const [key,value] of Object.entries(fuses))if(key!=='version')assert.equal(wire[key],value?FuseState.ENABLE:FuseState.DISABLE);
const files=listPackage(asar);
assert.ok(files.some(path=>path.replaceAll('\\','/')==='/src/main.mjs'));
assert.ok(!files.some(path=>/\/(tests|scripts|node_modules)\//.test(path.replaceAll('\\','/'))||/jev\.env|sqlite\.db|cache\.db/.test(path)));
const bytes=await readFile(executable),binary=bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength);
const resources=NtExecutableResource.from(NtExecutable.from(binary)).entries;
assert.ok(resources.some(entry=>entry.type===3)&&resources.some(entry=>entry.type===14),'native icon resources required');
async function size(path){let total=0;for(const entry of await readdir(path,{withFileTypes:true})){const child=join(path,entry.name);total+=entry.isDirectory()?await size(child):(await stat(child)).size;}return total;}
async function entries(path,relative=''){const result=[];for(const entry of await readdir(path,{withFileTypes:true})){const name=relative+entry.name;if(entry.isDirectory())result.push(...await entries(join(path,entry.name),name+'/'));else result.push(name);}return result;}
const desktop={format:'jev-desktop-v1',ui:'electron',host_protocol:1,runtime_lifecycle:'owned-runtime',minimum_bootstrap_version:'0.3.0',electron:pkg.devDependencies.electron,product_version:productVersion,files:[...await entries(artifact),'JEV-DESKTOP.json'].sort()};
await writeFile(join(artifact,'JEV-DESKTOP.json'),JSON.stringify(desktop,null,2));
const report={artifact,entry:'Jev.Launcher.exe',not_a_full_runtime_bundle:true,publishable:false,electron:pkg.devDependencies.electron,package_version:productVersion,
 native_icon:true,fuses:wire,app_files:files,bytes:await size(artifact),sha256:{launcher:createHash('sha256').update(bytes).digest('hex'),asar:createHash('sha256').update(await readFile(asar)).digest('hex')}};
await writeFile(join(output,'artifact-verification.json'),JSON.stringify(report,null,2));
console.log(JSON.stringify({artifact,bytes:report.bytes,app_files:files.length,native_icon:true,publishable:false}));
