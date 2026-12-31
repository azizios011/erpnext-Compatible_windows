import { mountVueIsland } from "@framework/ui/island";

import Page from "./operation_tresorerie_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
