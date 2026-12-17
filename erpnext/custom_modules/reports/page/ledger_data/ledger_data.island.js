import { mountVueIsland } from "@framework/ui/island";

import Page from "./ledger_data.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
