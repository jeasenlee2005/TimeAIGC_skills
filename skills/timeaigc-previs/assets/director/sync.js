// Snapshot deltas. Only send touched shots or individual note IDs. Null means removal.
const fields=['shots','notes'];
const indexed=edits=>({shots:{...edits.shots},notes:Object.fromEntries(edits.notes.map(n=>[n.id,n]))});
export function difference(a,b){
    const left=indexed(a),right=indexed(b),result={shots:{},notes:{}};
    for(const kind of fields){
        for(const key of Object.keys({...left[kind],...right[kind]})){
            const before=left[kind][key]??null,after=right[kind][key]??null;
            if(JSON.stringify(before)!==JSON.stringify(after))result[kind][key]=[before,after];
        }
    }
    return result;
}
export const changed=patch=>fields.some(kind=>Object.keys(patch[kind]).length>0);

export function overlay(edits,patch,side=1){
    const state=indexed(edits);
    for(const kind of fields){
        for(const [key,pair] of Object.entries(patch[kind])){
            const value=pair[side];
            if(value==null)delete state[kind][key];
            else state[kind][key]=value;
        }
    }
    return structuredClone({shots:state.shots,notes:Object.values(state.notes)});
}

// A reply may arrive after the user has already begun their next gesture.
// Keep the *observed* value of any outstanding edit in its next compare-and-save.
export function rebase(sent,working,remote,history){
    const received=difference(sent,remote),ahead=difference(sent,working);
    for(const stack of history){
        if(!changed(received))continue;
        for(const step of stack)step.edits=overlay(step.edits,received);
    }
    return {base:overlay(remote,ahead,0),edits:overlay(remote,ahead),received};
}

export function journalKey(scene){
    return 'director-pending:'+location.pathname+scene.series+':'+scene.version;
}
export function journal(scene,rev,base,edits){
    const key=journalKey(scene);
    try{
        const changes=difference(base,edits);
        if(changed(changes))sessionStorage.setItem(key,JSON.stringify({rev,changes}));
        else sessionStorage.removeItem(key);
        return true;
    }catch{return false}
}
export function recover(scene){
    try{return JSON.parse(sessionStorage.getItem(journalKey(scene))||'null')}catch{return null}
}
