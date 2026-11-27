/**
 * OAdev new UI — ja-JP dictionary (U0b).
 *
 * Every label of the new shell comes from here. Kept out of the upstream
 * catalogues (en-US / zh-CN): the new UI is Japanese first, and the upstream
 * locale machinery stays untouched. `{name}` placeholders are filled by `ot`.
 */
export const jaJP = {
  'rail.home': 'ホーム',
  'rail.inbox': '受信箱',
  'rail.other': 'その他',
  'rail.projects': 'プロジェクト',

  'col2.projects': 'プロジェクト',
  'col2.noProjects': 'プロジェクトはまだありません',
  'col2.other': 'その他の会話',
  'col2.uncategorized': '未分類',
  'col2.fixed.overview': '概要',
  'col2.fixed.tasks': 'タスク',
  'col2.fixed.issues': 'Issues',
  'col2.fixed.docs': '資料',
  'col2.fixed.team': 'チーム',
  'col2.fixed.workflows': 'ワークフロー',
  'col2.brief': '代表',
  'col2.notify': '通知',
  'col2.loadFailed': '読み込めませんでした',

  'screen.home': 'ホーム',
  'screen.inbox': '受信箱',
  'screen.other': 'その他',
  'screen.overview': '概要',
  'screen.tasks': 'タスク',
  'screen.issues': 'Issues',
  'screen.docs': '資料',
  'screen.team': 'チーム',
  'screen.workflows': 'ワークフロー',
  'screen.later': 'この画面は {stage} で入ります',
  'screen.notFound': '見つかりません',

  'overview.openTasks': '未完了のタスク',
  'overview.stalled': '停滞',
  'overview.docs': '資料',
  'overview.members': 'メンバー',
  'overview.openBrief': '{name} を開く',

  'chat.empty': 'まだ投稿はありません',
  'chat.loadOlder': '前の投稿を読む',
  'chat.loadFailed': '会話を読み込めませんでした',
  'chat.placeholder': '{name} へ送信',
  'chat.send': '送信',
  'chat.sending': '送信中',
  'chat.sendFailed': '送信できませんでした',
  'chat.approval': '承認の依頼',
  'chat.you': 'あなた',

  'panel.toggle': '右パネル',
  'panel.channel': 'チャンネル',
  'panel.participants': '参加エージェント',
  'panel.threads': 'スレッド',
  'panel.noThreads': 'スレッドはありません',

  'search.open': '検索',
  'search.placeholder': 'プロジェクト・チャンネル・画面を名前で探す',
  'search.empty': '見つかりません',
  'search.group.screens': '画面',
  'search.group.projects': 'プロジェクト',
  'search.group.channels': 'チャンネル',

  'conn.offline': 'リアルタイム接続が切れています。再接続中（{seconds}s 後）',
  'conn.polling': 'リアルタイム接続なし。{seconds}s ごとに更新しています',

  'legacy.open': '旧 UI で開く',
  'legacy.switchToNew': '新しい UI に切り替える',
  'legacy.switching': '切り替え中',

  'gate.loading': '読み込み中',
  'gate.signIn': 'サインインしてください',
  'gate.noAccess': 'このワークスペースには入れません',
  'gate.notFound': 'ワークスペースが見つかりません',
  'gate.failed': '読み込めませんでした',
  'gate.retry': '再試行',
  'gate.missingToken': 'ワークスペースのトークンが必要です（?token=）',

  'drawer.menu': 'メニュー',
} as const;

export type OtKey = keyof typeof jaJP;

export function ot(key: OtKey, params?: Record<string, string | number>): string {
  let text: string = jaJP[key];
  if (params) {
    for (const [k, v] of Object.entries(params)) text = text.split(`{${k}}`).join(String(v));
  }
  return text;
}
