import { mountVueIsland } from "@framework/ui/island";

import Page from "./bilan.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
