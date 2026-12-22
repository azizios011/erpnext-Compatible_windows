import { mountVueIsland } from "@framework/ui/island";

import Page from "./lettrage.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
