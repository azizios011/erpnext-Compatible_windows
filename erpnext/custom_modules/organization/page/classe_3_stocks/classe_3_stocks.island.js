import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_3_stocks.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
