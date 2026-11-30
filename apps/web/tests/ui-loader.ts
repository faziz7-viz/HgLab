// Compile real local TSX for server-rendered component assertions; no DOM or module mocks.
import {registerHooks} from 'node:module';
import {readFileSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {loadBindings,transformSync} from 'next/dist/build/swc/index.js';
await loadBindings();
registerHooks({
 resolve(specifier,context,nextResolve){try{return nextResolve(specifier,context);}catch(error){if(['next/link','next/navigation'].includes(specifier))return nextResolve(specifier+'.js',context);if((specifier.startsWith('.')||specifier.startsWith('/'))&&context.parentURL?.includes('/apps/web/')){const base=new URL(specifier,context.parentURL);for(const ext of ['.ts','.tsx']){const url=new URL(base.href+ext);if(existsSync(fileURLToPath(url)))return nextResolve(url.href,context);}}throw error;}},
 load(url,context,nextLoad){if(url.endsWith('.tsx')&&url.includes('/apps/web/')){const source=readFileSync(fileURLToPath(url),'utf8');return {format:'module',source:transformSync(source,{filename:fileURLToPath(url),jsc:{parser:{syntax:'typescript',tsx:true},transform:{react:{runtime:'automatic'}}},module:{type:'es6'}}).code,shortCircuit:true};}return nextLoad(url,context);},
});
