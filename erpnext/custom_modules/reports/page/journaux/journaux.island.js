import { mountVueIsland } from "@framework/ui/island";

import Page from "./journaux.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
