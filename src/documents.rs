//! Local, read-only document text extraction. No external applications or embedded code.
use anyhow::{Context,Result,ensure};
use std::{fs,io::{Read,Cursor},path::Path};
const MAX_INPUT:usize=64*1024*1024;
const MAX_TEXT:usize=16*1024*1024;
const MAX_MEMBER:usize=32*1024*1024;
const MAX_MEMBERS:usize=4096;
const MAX_PAGES:usize=2000;
pub const EXTENSIONS:&[&str]=&["pdf","epub","doc","docx","txt","md","markdown","csv","tsv","log","text","html","htm","xhtml"];
pub fn extract(path:&Path)->Result<String>{
    let meta=fs::metadata(path)?;
    ensure!(meta.is_file()&&meta.len()<=MAX_INPUT as u64,"Document exceeds the 64 MiB input limit");
    let ext=path.extension().and_then(|s|s.to_str()).unwrap_or("").to_ascii_lowercase();
    ensure!(EXTENSIONS.contains(&ext.as_str()),"Unsupported document format");
    let mut bytes=Vec::new();
    fs::File::open(path)?.take(MAX_INPUT as u64+1).read_to_end(&mut bytes)?;
    ensure!(bytes.len()<=MAX_INPUT,"Document exceeds the 64 MiB input limit");
    let text=match ext.as_str(){
        "pdf"=>pdf(&bytes)?,
        "epub"=>epub(&bytes)?,
        "docx"=>docx(&bytes)?,
        "doc"=>legacy_doc(&bytes)?,
        "html"|"htm"|"xhtml"=>html_text(&decode_text(&bytes)?)?,
        _=>decode_text(&bytes)?,
    };
    let text=text.replace("\r\n","\n").replace('\r',"\n");
    ensure!(!text.trim().is_empty(),"No readable text found (scanned documents need OCR)");
    ensure!(text.len()<=MAX_TEXT,"Document text exceeds the 16 MiB limit");
    Ok(text)
}
fn bounded_push(out:&mut String,text:&str)->Result<()>{
    ensure!(out.len().checked_add(text.len()).is_some_and(|n|n<=MAX_TEXT),"Document text exceeds the 16 MiB limit");
    out.push_str(text);Ok(())
}
fn utf16(bytes:&[u8],little:bool)->Result<String>{
    ensure!(bytes.len()%2==0,"Invalid UTF-16 document");
    let words:Vec<u16>=bytes.chunks_exact(2).map(|c|if little{u16::from_le_bytes([c[0],c[1]])}else{u16::from_be_bytes([c[0],c[1]])}).collect();
    Ok(String::from_utf16(&words)?)
}
fn decode_text(bytes:&[u8])->Result<String>{
    let text=if let Some(rest)=bytes.strip_prefix(b"\xef\xbb\xbf"){String::from_utf8(rest.to_vec())?}
    else if let Some(rest)=bytes.strip_prefix(b"\xff\xfe"){utf16(rest,true)?}
    else if let Some(rest)=bytes.strip_prefix(b"\xfe\xff"){utf16(rest,false)?}
    else if let Ok(v)=std::str::from_utf8(bytes){v.to_owned()}
    else{encoding_rs::WINDOWS_1252.decode(bytes).0.into_owned()};
    ensure!(!text.chars().any(|c|c=='\0'||(c.is_control()&&!matches!(c,'\t'|'\r'|'\n'|'\x0c'))),"Not a supported text document");
    Ok(text)
}
fn pdf(bytes:&[u8])->Result<String>{
    ensure!(bytes.starts_with(b"%PDF-"),"Invalid PDF");
    let doc=lopdf::Document::load_mem(bytes).context("Cannot read PDF")?;
    ensure!(!doc.is_encrypted(),"Password-protected PDF is not supported");
    let pages=doc.get_pages();
    ensure!(pages.len()<=MAX_PAGES,"PDF exceeds the 2000-page limit");
    let mut out=String::new();
    for page in pages.keys(){
        let text=doc.extract_text(&[*page]).context("Cannot extract PDF page text")?;
        if text.trim().is_empty(){continue;}
        if !out.is_empty(){bounded_push(&mut out,"\n\n")?;}
        bounded_push(&mut out,text.trim_end())?;
    }
    Ok(out)
}
type Archive<'a>=zip::ZipArchive<Cursor<&'a [u8]>>;
fn archive(bytes:&[u8])->Result<Archive<'_>>{
    let z=zip::ZipArchive::new(Cursor::new(bytes))?;
    ensure!(z.len()<=MAX_MEMBERS,"Too many archive entries");
    Ok(z)
}
fn member(z:&mut Archive<'_>,name:&str,total:&mut usize)->Result<String>{
    let mut f=z.by_name(name).with_context(||format!("Missing document entry: {name}"))?;
    ensure!(!f.is_dir()&&!f.is_symlink()&&f.size()<=MAX_MEMBER as u64,"Invalid or oversized document entry");
    let mut b=Vec::new();
    (&mut f).take(MAX_MEMBER as u64+1).read_to_end(&mut b)?;
    ensure!(b.len()<=MAX_MEMBER,"Document entry exceeds limit");
    *total=total.checked_add(b.len()).context("Document expanded size overflow")?;
    ensure!(*total<=MAX_INPUT,"Document expanded size exceeds limit");
    // XML declared encodings are normally UTF-8; accept UTF-16 with BOM.
    if let Some(b)=b.strip_prefix(b"\xff\xfe"){utf16(b,true)}
    else if let Some(b)=b.strip_prefix(b"\xfe\xff"){utf16(b,false)}
    else{Ok(String::from_utf8(b)?.trim_start_matches('\u{feff}').to_owned())}
}
fn xml(s:&str)->Result<roxmltree::Document<'_>>{
    // roxmltree does not resolve external entities. Limit DOM nodes explicitly.
    Ok(roxmltree::Document::parse_with_options(s,roxmltree::ParsingOptions{allow_dtd:false,nodes_limit:500_000,..Default::default()})?)
}
const WORD_NS:&str="http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const WORD_STRICT:&str="http://purl.oclc.org/ooxml/wordprocessingml/main";
fn word(n:roxmltree::Node<'_,'_>,name:&str)->bool{
    n.is_element()&&n.tag_name().name()==name&&matches!(n.tag_name().namespace(),Some(WORD_NS|WORD_STRICT))
}
fn docx(bytes:&[u8])->Result<String>{
    let mut z=archive(bytes)?;let mut total=0;
    let s=member(&mut z,"word/document.xml",&mut total)?;
    let d=xml(&s)?;
    let body=d.descendants().find(|n|word(*n,"body")).context("Missing Word document body")?;
    let mut out=String::new();
    for p in body.descendants().filter(|n|word(*n,"p")){
        if p.ancestors().skip(1).any(|n|word(n,"p")){continue;}
        for n in p.descendants(){
            if n.ancestors().any(|a|word(a,"del")||word(a,"moveFrom")||word(a,"instrText")){continue;}
            if word(n,"t"){bounded_push(&mut out,n.text().unwrap_or(""))?;}
            if word(n,"tab"){bounded_push(&mut out,"\t")?;}
            if word(n,"br")||word(n,"cr"){bounded_push(&mut out,"\n")?;}
        }
        bounded_push(&mut out,"\n")?;
    }
    Ok(out.trim_end_matches('\n').to_owned())
}
// Resolve an EPUB-local URI relative to the OPF, without filesystem access.
fn href(base:&str,relative:&str)->Result<String>{
    let relative=relative.split('#').next().unwrap_or("");
    ensure!(!relative.is_empty()&&!relative.starts_with('/')&&!relative.contains(['\\',':','?','\0']),"Invalid EPUB link");
    let mut decoded=Vec::new();let b=relative.as_bytes();let mut i=0;
    while i<b.len(){
        if b[i]==b'%'{
            ensure!(i+2<b.len(),"Invalid EPUB escape");
            let h=std::str::from_utf8(&b[i+1..i+3])?;
            decoded.push(u8::from_str_radix(h,16)?);i+=3;
        }else{decoded.push(b[i]);i+=1;}
    }
    let decoded=String::from_utf8(decoded)?;
    ensure!(!decoded.starts_with('/')&&!decoded.contains(['\\',':','?','\0']),"Invalid EPUB URI");
    let mut seg:Vec<&str>=base.rsplit_once('/').map_or(Vec::new(),|(p,_)|p.split('/').collect());
    for part in decoded.split('/'){
        match part{""|"."=>{}, ".."=>{ensure!(seg.pop().is_some(),"EPUB link escapes archive");}, _=>seg.push(part)}
    }
    ensure!(!seg.is_empty(),"Invalid EPUB URI");Ok(seg.join("/"))
}
fn epub(bytes:&[u8])->Result<String>{
    let mut z=archive(bytes)?;let mut total=0;
    let container=member(&mut z,"META-INF/container.xml",&mut total)?;
    let d=xml(&container)?;
    let opf=d.descendants().find(|n|n.has_tag_name("rootfile")).and_then(|n|n.attribute("full-path")).context("Missing EPUB package")?;
    let opf=href("",opf)?;
    let s=member(&mut z,&opf,&mut total)?;
    let d=xml(&s)?;
    let manifest=d.descendants().find(|n|n.has_tag_name("manifest")).context("Missing EPUB manifest")?;
    let spine=d.descendants().find(|n|n.has_tag_name("spine")).context("Missing EPUB spine")?;
    let mut out=String::new();
    for item in spine.children().filter(|n|n.has_tag_name("itemref")){
        let id=item.attribute("idref").context("Invalid EPUB spine")?;
        let m=manifest.children().find(|n|n.has_tag_name("item")&&n.attribute("id")==Some(id)).context("Missing EPUB spine item")?;
        if m.attribute("media-type").is_some_and(|t|t.starts_with("image/")){continue;}
        ensure!(matches!(m.attribute("media-type"),Some("application/xhtml+xml"|"text/html")),"Unsupported EPUB spine format");
        let path=href(&opf,m.attribute("href").context("Missing EPUB href")?)?;
        let html=member(&mut z,&path,&mut total)?;
        let text=html_text(&html)?;
        if !text.trim().is_empty(){
            if !out.is_empty(){bounded_push(&mut out,"\n\n")?;}
            bounded_push(&mut out,&text)?;
        }
    }
    Ok(out)
}
fn html_text(s:&str)->Result<String>{
    let html=scraper::Html::parse_document(s);
    let selector=scraper::Selector::parse("body").unwrap();
    let body=html.select(&selector).next().unwrap_or_else(||html.root_element());
    let mut out=String::new();
    let mut last_block=None;
    let mut count=0;
    let hidden=|n:&str|matches!(n,"script"|"style"|"head"|"template"|"noscript"|"svg"|"math");
    let block=|n:&str|matches!(n,"p"|"div"|"li"|"h1"|"h2"|"h3"|"h4"|"h5"|"h6"|"section"|"blockquote"|"pre"|"td"|"article"|"dl"|"dd"|"dt");
    for n in body.descendants(){
        count+=1;ensure!(count<=500_000,"Too many HTML nodes");
        if n.ancestors().filter_map(scraper::ElementRef::wrap).any(|e|hidden(e.value().name())){continue;}
        if let Some(e)=scraper::ElementRef::wrap(n){
            if e.value().name()=="br"&&!out.ends_with('\n'){bounded_push(&mut out,"\n")?;}
        }
        if let scraper::node::Node::Text(t)=n.value(){
            let text:&str=t;
            if text.trim().is_empty(){if !out.is_empty()&&!out.ends_with([' ','\n']){bounded_push(&mut out," ")?;}continue;}
            let here=n.ancestors().filter_map(scraper::ElementRef::wrap).find(|e|block(e.value().name())).map(|e|e.id());
            if here!=last_block&&!out.trim().is_empty(){while out.ends_with(' '){out.pop();}if !out.ends_with('\n'){bounded_push(&mut out,"\n")?;}}
            last_block=here;
            let leading=text.starts_with(char::is_whitespace);
            let trailing=text.ends_with(char::is_whitespace);
            if leading&&!out.is_empty()&&!out.ends_with([' ','\n']){bounded_push(&mut out," ")?;}
            bounded_push(&mut out,&text.split_whitespace().collect::<Vec<_>>().join(" "))?;
            if trailing&&!out.ends_with([' ','\n']){bounded_push(&mut out," ")?;}
        }
    }
    Ok(out.trim().to_owned())
}
fn u16at(b:&[u8],p:usize)->Result<u16>{Ok(u16::from_le_bytes(b.get(p..p+2).context("Malformed Word document")?.try_into()?))}
fn u32at(b:&[u8],p:usize)->Result<u32>{Ok(u32::from_le_bytes(b.get(p..p+4).context("Malformed Word document")?.try_into()?))}
fn cfb_stream(c:&mut cfb::CompoundFile<Cursor<&[u8]>>,name:&str)->Result<Vec<u8>>{
    let stream=c.open_stream(name)?;
    let mut out=Vec::new();stream.take(MAX_INPUT as u64+1).read_to_end(&mut out)?;
    ensure!(out.len()<=MAX_INPUT,"Word document stream too large");Ok(out)
}
// MS-DOC Word 97–2003 compound document. Read only the main story's CLX piece
// table; no embedded objects, macros, headers, comments or external links.
fn legacy_doc(bytes:&[u8])->Result<String>{
    let mut c=cfb::CompoundFile::open(Cursor::new(bytes)).context("Not a supported binary Word document")?;
    let w=cfb_stream(&mut c,"/WordDocument")?;
    ensure!(u16at(&w,0)?==0xa5ec&&u16at(&w,2)?>=0x00c1,"Only Word 97–2003 binary DOC is supported");
    let flags=u16at(&w,10)?;
    ensure!(flags&0x8100==0,"Password-protected DOC is not supported");
    let table=cfb_stream(&mut c,if flags&0x0200!=0{"/1Table"}else{"/0Table"})?;
    let lw=34+2*u16at(&w,32)? as usize;
    let lwcount=u16at(&w,lw)? as usize;
    ensure!(lwcount>=4,"Invalid Word FIB");
    let ccp=u32at(&w,lw+2+12)? as usize;
    ensure!(ccp<=MAX_TEXT,"Word main story is too large");
    let fc_base=lw+2+4*lwcount;
    ensure!(u16at(&w,fc_base)?>=34,"Missing Word piece table");
    let fc=u32at(&w,fc_base+2+33*8)? as usize;
    let lcb=u32at(&w,fc_base+2+33*8+4)? as usize;
    let clx=table.get(fc..fc.checked_add(lcb).context("Invalid CLX")?).context("Invalid CLX")?;
    let mut p=0;
    while clx.get(p)==Some(&1){
        p=p.checked_add(3+u16at(clx,p+1)? as usize).context("Invalid CLX")?;
    }
    ensure!(clx.get(p)==Some(&2),"Missing Word piece table");
    let nbytes=u32at(clx,p+1)? as usize;
    let plc=clx.get(p+5..p+5+nbytes).context("Malformed Word piece table")?;
    ensure!(nbytes>=4&&(nbytes-4)%12==0,"Malformed Word piece table");
    let n=(nbytes-4)/12;ensure!(n<=500_000,"Too many Word text pieces");
    let mut units=Vec::new();
    for i in 0..n{
        let start=u32at(plc,4*i)? as usize;
        let end=u32at(plc,4*(i+1))? as usize;
        ensure!(end>=start,"Malformed Word positions");
        if start>=ccp{break;}
        let count=end.min(ccp)-start;
        let raw=u32at(plc,4*(n+1)+8*i+2)?;
        let compressed=raw&0x4000_0000!=0;
        let offset=(raw&0x3fff_ffff) as usize/if compressed{2}else{1};
        let length=count*if compressed{1}else{2};
        let b=w.get(offset..offset.checked_add(length).context("Invalid Word text offset")?).context("Invalid Word text piece")?;
        if compressed{units.extend(encoding_rs::WINDOWS_1252.decode(b).0.encode_utf16());}
        else{units.extend(b.chunks_exact(2).map(|c|u16::from_le_bytes([c[0],c[1]])));}
    }
    let text=String::from_utf16_lossy(&units);
    let mut out=String::new();
    let mut field=Vec::new(); // suppress field codes, keep displayed results
    for ch in text.chars(){
        match ch{
            '\u{13}'=>field.push(false),
            '\u{14}'=>{if let Some(v)=field.last_mut(){*v=true;}},
            '\u{15}'=>{field.pop();},
            _ if field.iter().any(|v|!*v)=>{},
            '\r'|'\u{0b}'|'\u{0c}'|'\u{07}'=>out.push('\n'),
            '\t'=>out.push('\t'),
            c if !c.is_control()=>out.push(c),
            _=>{}
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests{
    use super::*;
    use std::io::Write;
    fn zipped(entries:&[(&str,&str)])->Vec<u8>{
        let mut w=zip::ZipWriter::new(Cursor::new(Vec::new()));
        for (name,text) in entries{w.start_file(*name,zip::write::SimpleFileOptions::default()).unwrap();w.write_all(text.as_bytes()).unwrap();}
        w.finish().unwrap().into_inner()
    }
    #[test] #[ignore="Requires private QA document fixtures"] fn real_document_fixtures(){
        let root=std::path::PathBuf::from(std::env::var_os("VOICE_AI_DOCUMENT_FIXTURES").unwrap());
        let text=|name:&str|extract(&root.join(name)).unwrap_or_else(|e|panic!("{name}: {e:#}"));
        let plain="First paragraph with café and ação.\n\nSecond paragraph with an ending.";
        for name in ["plain-utf8.txt","plain-utf16.txt","plain-windows1252.txt"]{
            assert_eq!(text(name).trim_end(),plain);
        }
        let pdf=text("mixed.pdf");assert!(pdf.find("FIRST PAGE PARAGRAPH.").unwrap()<pdf.find("SECOND PAGE PARAGRAPH.").unwrap());
        if root.join("files-only/mixed-with-image-only-page.pdf").is_file(){
            let mixed=text("files-only/mixed-with-image-only-page.pdf");
            assert!(mixed.find("FIRST TEXT PAGE").unwrap()<mixed.find("LAST TEXT PAGE").unwrap());
            assert!(!mixed.contains("\n\n\n"));
        }
        let epub=text("ordered.epub");
        assert!(epub.find("First chapter").unwrap()<epub.find("Second chapter").unwrap());
        assert!(epub.contains("First paragraph with café and ação.")&&epub.contains("Second paragraph.")&&!epub.contains("NOT NARRATION")&&!epub.contains("NOT BODY"));
        assert_eq!(text("sample.docx"),"First paragraph with café and ação.\nSecond paragraph.");
        for name in ["SampleDoc.doc","HeaderFooterUnicode.doc"]{
            let body=text(name);assert!(!body.trim().is_empty(),"{name}");
            if name=="SampleDoc.doc"{assert!(body.find("This is page 1").unwrap()<body.find("This is page two").unwrap());}
            else {assert!(body.contains("Molière")&&body.contains('£')&&body.contains('€'));}
            println!("{name}: {} bytes, {:?}",body.len(),body.chars().take(300).collect::<String>());
        }
        assert!(text("simple.md").contains("# Chapter One\n\nFirst paragraph."));
        assert!(text("simple.csv").contains("1,First paragraph\n2,Second paragraph"));
        let html=text("simple.html");
        assert!(html.find("First paragraph.").unwrap()<html.find("Second paragraph.").unwrap());
        for hidden in ["HIDDEN SCRIPT","HIDDEN STYLE","NOT NARRATION"]{assert!(!html.contains(hidden));}
        for name in ["images-only.pdf","image.png"]{assert!(extract(&root.join(name)).is_err(),"{name}");}

    }
    #[test] fn plain_text_and_boms(){
        assert_eq!(decode_text(b"\xef\xbb\xbfA\r\nB").unwrap(),"A\r\nB");
        assert_eq!(decode_text(b"\xff\xfeA\0\n\0B\0").unwrap(),"A\nB");
        assert!(decode_text(b"x\0y").is_err());
    }
    #[test] fn word_xml_paragraphs(){
        let z=zipped(&[("word/document.xml",r#"<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>One &amp; two.</w:t></w:r></w:p><w:p><w:r><w:t>Next</w:t><w:br/><w:t>Line</w:t></w:r></w:p></w:body></w:document>"#)]);
        assert_eq!(docx(&z).unwrap(),"One & two.\nNext\nLine");
    }
    #[test] fn epub_spine_order(){
        let z=zipped(&[("META-INF/container.xml",r#"<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>"#),("OPS/book.opf",r#"<package><manifest><item id="b" href="b.xhtml" media-type="application/xhtml+xml"/><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>"#),("OPS/b.xhtml","<html><body><p>Second</p></body></html>"),("OPS/a.xhtml","<html><body><p>First &amp; foremost</p><script>never read</script><p>Next</p></body></html>")]);
        assert_eq!(epub(&z).unwrap(),"First & foremost\nNext\n\nSecond");
        assert!(href("OPS/book.opf","../../bad").is_err());
    }
}
