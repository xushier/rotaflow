import { createRouter, createWebHistory } from 'vue-router'

import AssignmentView from './views/AssignmentView.vue'
import InvalidView from './views/InvalidView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/a/:token', name: 'assignment', component: AssignmentView },
    { path: '/:pathMatch(.*)*', name: 'invalid', component: InvalidView },
  ],
})

export default router
