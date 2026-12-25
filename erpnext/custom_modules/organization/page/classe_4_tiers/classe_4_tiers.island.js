import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_4_tiers.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
