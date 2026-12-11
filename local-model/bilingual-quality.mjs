const examples={
 en:[['What is the capital of Italy? Answer with the city only.','Rome'],['What is 4 + 6? Answer only with the number.','10'],['Translate the Spanish word "libro" into English. Answer with one word.','book'],['Return only the word YES in uppercase.','YES']],
 tr:[['Almanya’nın başkenti neresidir? Sadece şehir adını yaz.','Berlin'],['4 + 6 kaç eder? Sadece sayıyı yaz.','10'],['İngilizce "book" kelimesinin Türkçesini tek kelime olarak yaz.','kitap'],['Yalnızca EVET kelimesini yaz.','EVET']]
};
export function scoreAnswer(actual,expected,{caseSensitive=false}={}){
 const normalize=value=>{const text=value.normalize('NFKC').trim();return caseSensitive?text:text.replace(/[.!?]+$/u,'').trim().toLocaleLowerCase('tr');};
 return normalize(actual)===normalize(expected);
}
export function advisoryMessages(language,prompt){
 if(!Object.hasOwn(examples,language))throw Error('Unsupported language');
 if(typeof prompt!=='string'||!prompt.trim()||prompt.length>1000)throw Error('Invalid prompt');
 return [...examples[language].flatMap(([content,answer])=>[{role:'user',content},{role:'assistant',content:answer}]),{role:'user',content:prompt}];
}
