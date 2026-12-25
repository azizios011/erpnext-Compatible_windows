import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_5_financiers.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
