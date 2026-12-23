import { mountVueIsland } from "@framework/ui/island";

import Page from "./bank_reconciliation_tool.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
