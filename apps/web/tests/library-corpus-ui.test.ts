import './ui-loader.ts';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {emptyLibraryCorpusState} from '../src/lib/library-corpus.ts';
import {snapshot,options} from './hybrid-fixtures.ts';
const ui=await import('../src/components/library-corpus-scope.tsx').catch(()=>({})) as Record<string,any>;
const props={state:emptyLibraryCorpusState(),onMode(){},onPrepare(){},onRefresh(){},pollStopped:false};
const render=(extra={})=>renderToStaticMarkup(createElement(ui.LibraryCorpusScope,{...props,...extra}));
test('whole Library is the default scope and exclusions are visible',()=>{
 assert.equal(typeof ui.LibraryCorpusScope,'function');
 const html=render({state:{...props.state,sources:snapshot.members,excluded:[{id:'received',title:'Pending paper',reason:'Received; parsed text is not available.'}]}});
 assert.match(html,/<input(?=[^>]*value="all")(?=[^>]*checked="")[^>]*>/);
 assert.match(html,/All parsed sources/);assert.match(html,/Choose a saved snapshot/);
 assert.match(html,/Pending paper/);assert.match(html,/parsed text is not available/);
 assert.match(html,/Prepare all parsed sources/);
 assert.match(html,/most relevant passages/);
});
test('loading and indexing prevent duplicate preparation while ready scope lists its document count',()=>{
 assert.match(render({state:{...props.state,loading:true}}),/<button[^>]*disabled=""[^>]*>Prepare all parsed sources/);
 assert.match(render({state:{...props.state,sources:snapshot.members,denseSnapshot:{...options.dense_snapshots[0],status:'indexing'}}}),/<button[^>]*disabled=""[^>]*>Preparing search/);
 const html=render({state:{...props.state,sources:snapshot.members,snapshot,denseSnapshot:options.dense_snapshots[0]}});
 assert.match(html,/Ready across all 1 parsed source/);
 assert.doesNotMatch(html,/Prepare all parsed sources/);
 const failed=render({state:{...props.state,sources:snapshot.members,error:'Complete Library unavailable'}});
 assert.match(failed,/role="alert"[^>]*>Complete Library unavailable/);
 assert.match(failed,/<button[^>]*disabled=""[^>]*>Prepare all parsed sources/);
});
