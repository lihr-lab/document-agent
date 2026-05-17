let historyRecords = [];

function loadHistory() {
    const saved = localStorage.getItem('doc_extract_history');
    if (saved) {
        historyRecords = JSON.parse(saved);
    }
    renderHistoryList();
}

function renderHistoryList() {
    const container = document.getElementById('historyList');
    const clearBtn = document.getElementById('clearHistory');

    if (historyRecords.length === 0) {
        container.innerHTML = '<div class="empty-state">暂无历史记录</div>';
        clearBtn.style.display = 'none';
        return;
    }

    container.innerHTML = historyRecords.map((record, i) => `
        <div class="history-item" onclick="showDetail(${i})">
            <div class="history-item-title">📄 ${record.file_count} 个文档 | ${record.headers.length} 个字段</div>
            <div class="history-item-time">${record.time}</div>
        </div>
    `).join('');
    clearBtn.style.display = 'block';
}

function showDetail(index) {
    const record = historyRecords[index];
    if (!record || !record.data) return;

    const data = record.data;
    let success = 0;
    data.data.forEach(row => {
        let ok = true;
        data.headers.forEach(h => { if (!row[h] || String(row[h]).includes('ERROR')) ok = false; });
        if (ok) success++;
    });

    document.getElementById('detailContent').innerHTML = `
        <div class="stats-grid">
            <div class="stat-card"><div class="stat-value">${data.file_count}</div><div>文档数</div></div>
            <div class="stat-card"><div class="stat-value">${data.headers.length}</div><div>字段数</div></div>
            <div class="stat-card"><div class="stat-value">${Math.round(success/data.file_count*100)}%</div><div>成功率</div></div>
        </div>
        <div class="table-container">
            <table style="width:100%">
                <thead>
                    <tr>
                        <th>#</th>
                        ${data.headers.map(h => `<th>${h}</th>`).join('')}
                        <th>文件名</th>
                    </tr>
                </thead>
                <tbody>
                    ${data.data.map((row, i) => `
                        <tr>
                            <td>${i+1}</td>
                            ${data.headers.map(h => `<td>${row[h] || '-'}</td>`).join('')}
                            <td>${row.文件名 || '-'}</td>
                        </tr>
                    `).join('')}
                </tbody>
            </table>
        </div>
    `;
}

function clearHistory() {
    if (confirm('确定清空所有历史记录？')) {
        historyRecords = [];
        localStorage.removeItem('doc_extract_history');
        renderHistoryList();
        document.getElementById('detailContent').innerHTML = `
            <div class="empty-state">
                <i class="fas fa-folder-open" style="font-size: 64px; color: #ccc;"></i>
                <p>请从左侧选择一条记录查看详情</p>
            </div>
        `;
    }
}

loadHistory();
document.getElementById('clearHistory').onclick = clearHistory;