/* SPDX-License-Identifier: GPL-3.0-or-later */
package com.willwinder.ugs.platform.surfacescanner.nicopcb;

/** Acknowledgements lead physical completion. Only a completed stream + Idle may display 100%. */
final class PcbProgress {
    private PcbProgress(){}
    static int percent(int acknowledged,int total,boolean completedAndIdle){
        if(total<=0)return 0;
        int p=(int)(100L*Math.max(0,Math.min(total,acknowledged))/total);
        return completedAndIdle&&acknowledged>=total?100:Math.min(99,p);
    }
}
