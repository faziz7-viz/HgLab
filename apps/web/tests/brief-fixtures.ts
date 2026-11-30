/** Actual canonical service outputs from an isolated synthetic/provider-double workspace.
 * These are contract fixtures, never live scientific or human-review evidence. */
import {readFileSync} from 'node:fs';
export const fixture=JSON.parse(readFileSync(new URL('../../../services/api/tests/fixtures/m12-service-output.json',import.meta.url),'utf8'));
export const fresh=()=>structuredClone(fixture);
