<template>
  <Teleport to="body">
    <nav class="bottom-nav" aria-label="家长端导航">
      <router-link to="/parent" class="nav-item">
        <span class="nav-icon">🏠</span>
        <span>看板</span>
      </router-link>
      <router-link to="/parent/wishes" class="nav-item">
        <span class="nav-icon">💌</span>
        <span>心愿</span>
      </router-link>
      <router-link to="/stats" class="nav-item">
        <span class="nav-icon">📊</span>
        <span>统计</span>
      </router-link>
      <router-link to="/parent/manage" class="nav-item">
        <span class="nav-icon">⚙️</span>
        <span>管理</span>
      </router-link>
    </nav>
  </Teleport>
</template>
