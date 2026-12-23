import { mountVueIsland } from "@framework/ui/island";

import Page from "./treasury.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
