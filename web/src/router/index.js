import { createRouter, createWebHistory } from 'vue-router'
import AdminView from '../views/AdminView.vue'
import CompareView from '../views/CompareView.vue'
import HomeView from '../views/HomeView.vue'
import ReportView from '../views/ReportView.vue'
import SampleDetailView from '../views/SampleDetailView.vue'
import TrendView from '../views/TrendView.vue'
import UploadHistoryView from '../views/UploadHistoryView.vue'
import UploadView from '../views/UploadView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/home' },
    { path: '/home', name: 'home', component: HomeView },
    { path: '/upload', name: 'upload', component: UploadView },
    { path: '/uploads', name: 'uploads', component: UploadHistoryView },
    { path: '/report/:runId?', name: 'report', component: ReportView },
    {
      path: '/samples/:runId/:agentId',
      name: 'sample-detail',
      component: SampleDetailView,
    },
    { path: '/compare', name: 'compare', component: CompareView },
    { path: '/trend', name: 'trend', component: TrendView },
    { path: '/admin', name: 'admin', component: AdminView },
  ],
})

export default router
