<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="logo">AIXDR <span>智能体测试</span></div>

      <div class="nav-group-title">数据</div>
      <router-link class="nav-item" active-class="active" to="/home">🏠 首页 / 概览</router-link>
      <router-link class="nav-item" active-class="active" to="/upload">📤 数据上传</router-link>
      <router-link class="nav-item" active-class="active" to="/uploads">📋 上传记录</router-link>

      <div class="nav-group-title">报告</div>
      <router-link class="nav-item" active-class="active" to="/report">📊 批次报告</router-link>

      <div class="nav-group-title">分析</div>
      <router-link class="nav-item" active-class="active" to="/compare">🔄 版本对比</router-link>
      <router-link class="nav-item" active-class="active" to="/trend">📈 趋势分析</router-link>

      <div class="nav-group-title">管理</div>
      <router-link class="nav-item" active-class="active" to="/admin">⚙️ 智能体管理</router-link>

      <div class="sidebar-footer">AIXDR 智能体测试平台</div>
    </aside>

    <main class="main">
      <router-view />
    </main>
  </div>
</template>
