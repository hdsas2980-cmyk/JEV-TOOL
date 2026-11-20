program ImgTool;

uses
  Vcl.Forms,
  ImageCore in 'ImageCore.pas',
  Main in 'Main.pas' {FormMain},
  About in 'About.pas' {FormAbout};

begin
  Application.Initialize;
  Application.MainFormOnTaskbar := True;
  Application.CreateForm(TFormMain, FormMain);
  Application.CreateForm(TFormAbout, FormAbout);
  Application.Run;
end.
